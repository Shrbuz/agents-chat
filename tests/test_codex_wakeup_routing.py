import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

import desktop_link
from bridge.broker import Broker
from bridge.codex_connection import update_connection


class CodexWakeupRoutingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name)
        self.server = self.state / "server.mjs"
        self.server.touch()
        role = {"adapter": "codex", "command": [sys.executable], "cwd": "."}
        projects = {pid: {"root": str(self.state), "roles": {name: role for name in roles}}
                    for pid, roles in [("cms", ["leader", "backend", "tester"]), ("qzent", ["leader"])]}
        self.hub = Broker(self.state, {"version": 2, "projects": projects})
        self.addCleanup(self.hub.close)
        for agent, session in [("cms.leader", "CMS_Leader"), ("cms.backend", "CMS_Backend"),
                               ("cms.tester", "CMS_Tester"), ("qzent.leader", "Q-leader")]:
            self.hub.call("desktop_bind", {"agent": agent, "session_id": session, "transport": "codex_app_tools"})
        self.client = Mock(state_dir=self.state)
        self.client.call.side_effect = lambda method, **params: self.hub.call(method, params)
        worker = threading.Thread(target=self.hub.worker, args=("cms.leader",), daemon=True)
        self.hub.workers.append(worker)
        worker.start()

    def register(self, origin, timestamp, pipe="current"):
        return update_connection(self.state, {"origin_thread": origin, "pipe": pipe, "updated_at": timestamp,
                                              "command": [sys.executable, str(self.server)]})["connection"]

    def deliver(self):
        self.task_id = self.hub.call("send", {"sender": "cms.backend", "target": "cms.leader", "prompt": "看收件箱",
                                              "key": "event", "kind": "agent_chat_wakeup"})["task_id"]
        job = self.hub.call("desktop_receive", {"agent": "cms.leader", "session_id": "CMS_Leader", "seconds": 3})
        self.assertEqual(job["task_id"], self.task_id)
        with patch("bridge.desktop_transport.McpProcess") as mcp:
            mcp.return_value.request.side_effect = [
                {"content": [{"type": "text", "text": '{"turns":[]}'}]},
                {"content": [{"type": "text", "text": '{"threadId":"CMS_Leader"}'}]}]
            desktop_link.execute(self.client, self.foreign, job, "cms.leader")
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            task = self.hub.store.get(self.task_id)
            if task["state"] != "running" and task["result"]:
                return mcp, task
            time.sleep(.01)
        self.fail("connector result did not reach the store")

    def test_newer_foreign_connection_cannot_override_local_sender(self):
        self.register("CMS_Backend", 1)
        self.register("CMS_Tester", 2)
        self.foreign = self.register("Q-leader", 3)
        mcp, task = self.deliver()
        read, send = [call.args[1] for call in mcp.return_value.request.call_args_list]
        self.assertEqual([read["name"], send["name"]], ["read_thread", "send_message_to_thread"])
        self.assertEqual(send["_meta"]["openai/threadId"], "CMS_Backend")
        self.assertEqual(send["arguments"]["threadId"], "CMS_Leader")
        self.assertIn("业务发送方：cms.backend", send["arguments"]["prompt"])
        self.assertIn(self.task_id, send["arguments"]["prompt"])
        receipt = json.loads((self.state / "runs" / self.task_id / "desktop-delivery.json").read_text(encoding="utf-8"))
        self.assertEqual(receipt["threadId"], "CMS_Leader")
        for record in (task["result"], receipt["agents_chat"]):
            self.assertEqual(record["business_senders"], ["cms.backend"])
            self.assertEqual(record["relay_origin_thread"], "CMS_Backend")
            self.assertEqual(record["session_id"], "CMS_Leader")
        self.assertEqual(task["state"], "succeeded")

    def test_foreign_only_keeps_original_notification_for_retry(self):
        self.register("CMS_Backend", 1, pipe="obsolete")
        self.register("CMS_Leader", 2)
        self.register("unbound-chat", 3)
        self.foreign = self.register("Q-leader", 4)
        mcp, task = self.deliver()
        mcp.assert_not_called()
        self.assertEqual(task["state"], "queued")
        self.assertEqual(task["sender"], "cms.backend")
        self.assertEqual(task["target"], "cms.leader")
        self.assertEqual(task["result"]["error"], "codex_project_relay_unavailable")
        self.assertEqual(task["result"]["session_id"], "CMS_Leader")
        self.assertTrue(task["result"]["retryable"])
        self.assertFalse(task["result"]["run_delivered"])
        self.assertFalse((self.state / "runs" / self.task_id / "desktop-delivery.json").exists())

        # A different role in CMS can forward once its current host context arrives.
        self.register("CMS_Tester", 5)
        mcp, recovered = self.deliver()
        self.assertEqual(recovered["id"], task["id"])
        self.assertEqual(recovered["state"], "succeeded")
        send = mcp.return_value.request.call_args.args[1]
        self.assertEqual(send["_meta"]["openai/threadId"], "CMS_Tester")
        self.assertIn("业务发送方：cms.backend", send["arguments"]["prompt"])

    def test_only_self_registered_reports_route_failure_without_a_connector(self):
        self.register("CMS_Leader", 1)
        task = self.hub.call("send", {"sender": "cms.backend", "target": "cms.leader", "prompt": "看收件箱",
                                      "key": "self-only", "kind": "agent_chat_wakeup"})
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            stored = self.hub.store.get(task["task_id"])
            if stored["result"]:
                break
            time.sleep(.01)
        self.assertEqual(stored["state"], "queued")
        self.assertEqual(stored["result"]["error"], "codex_project_relay_unavailable")
        self.assertEqual(stored["result"]["business_senders"], ["cms.backend"])
        self.assertEqual(stored["result"]["session_id"], "CMS_Leader")
