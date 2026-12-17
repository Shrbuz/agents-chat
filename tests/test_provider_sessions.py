"""Contract and routing checks for on-demand provider sessions."""
import json
import os
from pathlib import Path
import queue
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from bridge.broker import Broker
from bridge.config import default_transport
from bridge.onboarding import _prompt, _write_mcp, endpoint_for
from bridge.runtime import parse_result, run_task
from bridge.session_clients import api_target, check_binding, loopback, notify_http, probe_http


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()

    def endpoint(self, adapter, script):
        exe = self.root / (adapter + ".py")
        exe.write_text(script, encoding="utf-8")
        return endpoint_for(adapter, self.root, command=[sys.executable, str(exe)])

    def turn(self, ep, key="one"):
        task = {"id": key, "sender": "test", "target": "role",
                "payload": {"timeout": 12, "prompt": "only A should see this"}}
        return run_task(task, {**ep, "_provider_session": "A"}, self.root,
                        lambda _: False, threading.Event())

    @unittest.skipUnless(os.name == "nt", "uses the Windows launcher")
    def test_packaged_cli_relays_messages_without_waiting_for_eof(self):
        from scripts.build_exe import build
        exe = build(self.root / "AgentsChat.Cli.exe", console=True)
        (self.root / "python-runtime.txt").write_text(sys.executable, encoding="utf-8")
        (self.root / "bridge.py").write_text(
            "import sys\nfor line in sys.stdin: print(line.strip(), flush=True)\n", encoding="utf-8")
        with subprocess.Popen([str(exe)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              creationflags=subprocess.CREATE_NO_WINDOW) as proc:
            lines = queue.Queue()
            def read_replies():
                for line in proc.stdout:
                    lines.put(line.strip())
            reader = threading.Thread(target=read_replies, daemon=True)
            reader.start()
            try:
                for msg in (b"initialize", b"tools/list"):
                    proc.stdin.write(msg + b"\n")
                    proc.stdin.flush()
                    self.assertEqual(lines.get(timeout=8), msg)
            finally:
                proc.stdin.close()
                proc.wait(timeout=8)
                reader.join(timeout=2)

    def test_codearts_desktop_onboarding_requires_only_the_mcp_connector(self):
        ep = endpoint_for("codearts_desktop", self.root)
        self.assertEqual((ep["mode"], ep["command"]), ("mcp_pull", []))
        cli = [sys.executable, str(self.root / "bridge.py")]
        cfg = _write_mcp(self.root, self.root / "cfg.json", "test", "a", "test.a", cli, ep["adapter"])
        conn = json.loads(cfg.read_text(encoding="utf-8"))["agents-chat-test-a"]
        self.assertEqual(conn["command"][:2], cli)
        self.assertEqual(conn["command"][-4:], ["--agent", "test.a", "--transport", "codearts_mcp"])
        guide = _prompt("test", self.root, "test.a", {**ep, "role":"a"}, [], "cli", cfg)
        self.assertIn("bridge_complete", guide)
        self.assertNotIn("--transport chat", guide)

    def test_zcode_binds_only_active_root_session_in_configured_project(self):
        db = self.root / "cli" / "db" / "db.sqlite"
        db.parent.mkdir(parents=True)
        rows = [("A", str(self.root), None, None, None), ("B", str(self.root.parent), None, None, None),
                ("archived", str(self.root), 1, None, None), ("deleted", str(self.root), None, 1, None),
                ("child", str(self.root), None, None, "A")]
        with sqlite3.connect(db) as conn:
            conn.execute("CREATE TABLE session (id, directory, time_archived, time_deleted, parent_id)")
            conn.executemany("INSERT INTO session VALUES (?, ?, ?, ?, ?)", rows)
        conn.close()
        ep = self.endpoint("zcode", "")
        ep["env"] = {"ZCODE_STORAGE_DIR": str(self.root)}
        check_binding(ep, "zcode_resume", "A")
        for session in ("B", "archived", "deleted", "child", "missing"):
            with self.subTest(session=session), self.assertRaisesRegex(ValueError, "workspace_mismatch"):
                check_binding(ep, "zcode_resume", session)

    def test_acp_only_returns_current_target_turn_and_never_reprompts(self):
        script = r"""
import json,sys,os
def send(**msg): print(json.dumps(dict(jsonrpc="2.0", **msg)), flush=True)
def update(s,text): send(method="session/update", params={"sessionId":s,"update":{"sessionUpdate":"agent_message_chunk","content":{"type":"text","text":text}}})
for line in sys.stdin:
    msg=json.loads(line)
    method=msg.get("method")
    if method=="initialize":
        send(id=msg["id"],result={"protocolVersion":1,"agentCapabilities":{"loadSession":True,"sessionCapabilities":{"list":{}}}})
    elif method=="session/list":
        send(id=msg["id"],result={"sessions":[{"sessionId":s,"cwd":os.getcwd()} for s in ["A","B"]]})
    elif method=="session/load":
        assert msg["params"]["sessionId"]=="A"
        update("A","historical")
        send(id=msg["id"],result={})
    elif method=="session/prompt":
        assert msg["params"]["sessionId"]=="A"
        with open("deliveries","a") as out: out.write("A\n")
        send(id=12,method="session/request_permission",params={"sessionId":"A"})
        assert json.loads(sys.stdin.readline())["result"]["outcome"]["outcome"]=="cancelled"
        update("B","another chat")
        update("A","ack-A")
        send(id=msg["id"],result={"stopReason":"end_turn"})
"""
        for adapter in ("gemini", "trae"):
            ep = self.endpoint(adapter, script)
            check_binding(ep, default_transport(adapter), "A")
            with self.assertRaisesRegex(ValueError, "missing_in_workspace"):
                check_binding(ep, default_transport(adapter), "missing")
            state, result = self.turn(ep, adapter)
            self.assertEqual((state, result["summary"], result["session_id"]), ("succeeded", "ack-A", "A"))
            state, result = self.turn(ep, adapter)
            self.assertEqual((state, result["error"]), ("failed", "provider_delivery_uncertain"))
        self.assertEqual((self.root/"deliveries").read_text().splitlines(), ["A", "A"])

    def test_codearts_and_comate_preflight_and_final_event(self):
        listener = socket.socket()
        self.addCleanup(listener.close)
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        for adapter in ("comate", "codearts"):
            ep = self.endpoint(adapter, """
import json, sys, os
a = sys.argv[1:]
if a[0] == "conv": print(json.dumps({"ok":True,"data":{"conv_id":"A","workspace":os.getcwd()}}))
elif a[0] == "export": print(json.dumps({"info":{"id":"A","directory":os.getcwd()}}))
elif "--conversation" in a:
    assert a[a.index("--conversation")+1]=="A" and "--disable-auto-approve" in a
    assert "only A" in open(a[a.index("--attach-file")+1],encoding="utf8").read()
    print(json.dumps({"type":"Completed","status":"ok","conversationId":"A","content":"comate-A"}))
else:
    assert a[a.index("--session")+1]=="A" and "--manual" in a
    assert "only A" in sys.stdin.read()
    print(json.dumps({"type":"text","sessionID":"A","part":{"text":"codearts-A"}}))
    print(json.dumps({"type":"step_finish","sessionID":"A","part":{"reason":"stop"}}))
""")
            if adapter == "codearts":
                ep["env"] = {"AGENTS_CHAT_CODEARTS_URL": f"http://127.0.0.1:{listener.getsockname()[1]}"}
            with self.assertRaisesRegex(ValueError, "mismatch"):
                check_binding(ep, default_transport(adapter), "B")
            state, result = self.turn(ep, adapter)
            self.assertEqual((state, result["summary"]), ("succeeded", adapter + "-A"))
        listener.close()
        with self.assertRaisesRegex(ValueError, "service_offline"):
            check_binding(ep, "codearts_attach", "A")

    def test_codebuddy_bind_notify_wait_via_broker(self):
        root, delivered = str(self.root), []
        class API(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def respond(self, obj):
                body = json.dumps({"data": obj}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                self.respond({"job":{"id":"A", "cwd":root, "alive":True, "status":"idle"}})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                delivered.append((self.path, body))
                self.respond({"delivered":True,"saved":False,"notice":"ok"})

        server = ThreadingHTTPServer(("127.0.0.1", 0), API)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        ep = {"adapter":"codebuddy","mode":"session_only","command":[],
              "env":{"AGENTS_CHAT_CODEBUDDY_URL":f"http://127.0.0.1:{server.server_port}"}}
        hub = Broker(self.root/"state", {"version":2,"projects":{"proj":{"root":root,
                     "roles":{"dev":ep,"tester":{"adapter":"fixture","command":[sys.executable]}}}}})
        self.addCleanup(hub.close)
        target = {"agent":"proj.dev","transport":"codebuddy_web","session_id":"A"}
        hub.call("desktop_bind", target)
        with self.assertRaisesRegex(ValueError, "mismatch"):
            hub.call("session_takeover", {**target,"session_id":"B"})
        self.assertEqual(hub.active_sessions()["dev"], "A")
        msg = {"sender":"proj.tester","target":"proj.dev","prompt":"hello","key":"stable"}
        with self.assertRaisesRegex(ValueError, "requires_notify"):
            hub.call("send", msg)
        hub.start()
        task = hub.call("send", {**msg,"kind":"agent_chat_wakeup"})
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            item = hub.store.get(task["task_id"])
            if item["state"] not in ("running","queued"):
                break
            time.sleep(.05)
        self.assertEqual(item["state"], "succeeded", item.get("result"))
        self.assertTrue(item["result"]["notification"])
        self.assertEqual(len(delivered), 1)
        self.assertEqual(delivered[0][0], "/api/v1/jobs/A/reply")
        self.assertIs(delivered[0][1]["bash"], False)

    def test_cloud_requires_matching_event_receipt_and_scoped_token(self):
        env = {"QODER_PAT":"test-secret"}
        with patch("bridge.session_clients.http_json", return_value={"id":"sess_A","type":"session"}):
            url, headers = probe_http("lingma", "sess_A", ".", env)
        self.assertEqual(url, "https://api.qoder.com.cn/api/v1/forward/sessions/sess_A")
        event = {"id":"evt_A", "type":"user.message", "session_id":"sess_A"}
        with patch("bridge.session_clients.http_json", return_value={"data":[event]}) as send:
            self.assertIn("evt_A", notify_http("lingma","sess_A","stable","hello",url,headers))
            self.assertEqual(send.call_args.args[1]["Idempotency-Key"], "stable")
        with patch("bridge.session_clients.http_json", return_value={"data":[dict(event, session_id="sess_B")]}):
            with self.assertRaisesRegex(ValueError, "receipt_missing"):
                notify_http("lingma","sess_A","stable","hello",url,headers)
        with self.assertRaisesRegex(ValueError, "auth_required"):
            api_target("lingma", "sess_A", {})
        with patch("bridge.session_clients.http_json", return_value={"data":{"saved":True,"delivered":False}}):
            with self.assertRaisesRegex(ValueError,"saved_only"):
                notify_http("codebuddy","A","stable","hello","unused",{})

    def test_loopback_validation_and_zcode_result(self):
        for url in ("https://example.com","http://localhost:12@bad.host","http://127.0.0.1:80?secret"):
            with self.assertRaises(ValueError):
                loopback(url)
        out, ok = parse_result("zcode", '{"sessionId":"sess_A","response":"ok"}',self.root/"final")
        self.assertTrue(ok)
        self.assertEqual(out["summary"],"ok")
