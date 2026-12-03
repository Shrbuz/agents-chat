"""Regression coverage for Codex app restart/runtime drift and wakeup recovery."""
import json
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
from pathlib import Path

from bridge.broker import Broker
from bridge.codex_activity import read_activity
from bridge.codex_connection import load_registry, update_connection
from bridge.desktop_transport import CodexDesktop, McpProcess


class CodexReconnectTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.state = self.root / "state"
        self.node_a = self.root / "node-a.exe"
        self.node_b = self.root / "node-b.exe"
        self.server = self.root / "server.mjs"
        for path in (self.node_a, self.node_b, self.server):
            path.write_text("fixture", encoding="utf-8")
        command = [sys.executable, str(Path(__file__).resolve().parents[1] /
                                       "examples" / "fixture_runtime.py")]
        raw = {"version": 2, "projects": {"demo": {
            "name": "Demo", "root": str(self.root), "roles": {
                "leader": {"adapter": "codex", "command": command, "cwd": "."},
                "tester": {"adapter": "codex", "command": command, "cwd": "."},
                "frontend": {"adapter": "qoder", "command": command, "cwd": "."},
            }}}}
        self.broker = Broker(self.state, raw)

    def tearDown(self):
        self.broker.close()
        self.temp.cleanup()

    def connection(self, pipe, node, origin):
        return {"pipe": pipe, "command": [str(node), str(self.server)],
                "origin_thread": origin, "updated_at": time.time()}

    def bind_codex_roles(self, connection):
        update_connection(self.state, connection)
        self.broker.call("desktop_bind", {"agent": "demo.leader", "session_id": "leader-chat",
                                           "transport": "codex_app_tools"})
        self.broker.call("desktop_bind", {"agent": "demo.tester", "session_id": "tester-chat",
                                           "transport": "codex_app_tools"})
        connection_id = connection.get("connection_id") or json.loads(
            (self.state / "codex-desktop.local.json").read_text(encoding="utf-8"))["connection_id"]
        for agent in ("demo.leader", "demo.tester"):
            self.broker.call("transport_report", {
                "agent": agent, "transport": "codex_app_tools", "state": "ready",
                "connection_id": connection_id})
        return connection_id

    def test_pipe_generation_refreshes_both_roles_without_touching_qoder(self):
        first = self.connection(r"\\.\pipe\codex-app-tools-A", self.node_a, "management-a")
        self.bind_codex_roles(first)
        self.broker.call("desktop_bind", {"agent": "demo.frontend", "session_id": "qoder-chat",
                                           "transport": "qoder_native"})
        (self.state / "qoder-native-status.json").write_text(json.dumps({
            "ready": True, "updated_at": time.time() * 1000}), encoding="utf-8")

        before = self.broker.call("health", {})
        self.assertTrue(before["transports"]["codex_app_tools"]["ok"])
        self.assertTrue(before["transports"]["qoder_native"]["ok"])

        second = self.connection(r"\\.\pipe\codex-app-tools-B", self.node_b, "management-b")
        refreshed = self.broker.call("transport_refresh", {"connection_context": second})
        self.assertTrue(refreshed["updated"])
        during = self.broker.call("health", {})
        self.assertTrue(during["degraded"])
        self.assertEqual({item["state"] for item in
                          during["transports"]["codex_app_tools"]["roles"]}, {"reconnecting"})
        self.assertTrue(during["transports"]["qoder_native"]["ok"])

        connection_id = refreshed["connection_id"]
        for agent in ("demo.leader", "demo.tester"):
            self.broker.call("transport_report", {
                "agent": agent, "transport": "codex_app_tools", "state": "ready",
                "connection_id": connection_id, "delivered": True})
        after = self.broker.call("health", {})
        self.assertTrue(after["transports"]["codex_app_tools"]["ok"])
        self.assertEqual(after["transports"]["codex_app_tools"]["consecutive_failures"], 0)
        self.assertIsNotNone(after["transports"]["codex_app_tools"]["last_success_at"])

    def test_sidebar_activity_pages_match_exact_local_chats(self):
        desktop = Mock()
        desktop.call.side_effect = [
            {"threads": [{"id": "old", "hostId": "remote", "status": "active"},
                         {"id": "recent", "hostId": "local", "status": "active"},
                         {"id": "unbound", "hostId": "local", "status": "idle"}],
             "nextCursor": "page2"},
            {"threads": [{"id": "old", "hostId": "local", "status": {"type": "idle"}}],
             "nextCursor": "page3"}]
        self.assertEqual(read_activity(desktop, {"old", "recent"}, threading.Event()),
                         {"old": "idle", "recent": "active"})
        self.assertEqual(desktop.call.call_count, 2)
        self.assertEqual(desktop.call.call_args.args[1]["cursor"], "page2")

    def test_role_activity_is_independent_of_tasks_and_expires(self):
        generation = self.bind_codex_roles(self.connection(
            r"\\.\pipe\codex-app-tools-A", self.node_a, "management"))
        def leader():
            roles = self.broker.call("roles", {})["projects"][0]["roles"]
            return next(role for role in roles if role["role"] == "leader")
        observer = self.broker.codex_activity
        for state in ("active", "idle", "notLoaded"):
            observer.latest = (generation, time.monotonic(), {"leader-chat": state})
            role = leader()
            self.assertEqual((role["session_activity"], role["running_tasks"]), (state, 0))
        for gen, age, chat in ((generation, 20, "leader-chat"), ("old-host", 0, "leader-chat"),
                               (generation, 0, "previous-chat")):
            observer.latest = (gen, time.monotonic() - age, {chat: "active"})
            self.assertEqual(leader()["session_activity"], "unknown")

    def test_activity_reconnects_when_dead_pipe_fails_on_write_and_close(self):
        generation = self.bind_codex_roles(self.connection(
            r"\\.\pipe\codex-app-tools-A", self.node_a, "management"))
        # Model an initialized MCP client whose host has since exited.
        dead = McpProcess.__new__(McpProcess)
        dead.process = Mock()
        dead.sequence = 0
        dead.closed = False
        dead.process.stdin.write.side_effect = OSError(22, "Invalid argument")
        dead.process.stdin.close.side_effect = OSError(22, "Invalid argument")
        with patch("bridge.desktop_transport.McpProcess", return_value=dead):
            old = CodexDesktop({"command": [], "pipe": "fixture", "origin_thread": "management"})

        recovered = Mock()
        recovered.call.return_value = {"threads": [
            {"id": "leader-chat", "hostId": "local", "status": "active"},
            {"id": "tester-chat", "hostId": "local", "status": "idle"}]}
        observer = self.broker.codex_activity
        stop = threading.Event()
        snapshots = []
        def after_poll(delay):
            snapshots.append(observer.snapshot(generation))
            if len(snapshots) == 2:
                stop.set()

        with patch("bridge.codex_activity.CodexDesktop", side_effect=[old, recovered]), \
                patch.object(stop, "wait", side_effect=after_poll):
            observer.run(stop)
        self.assertEqual(snapshots, [{}, {"leader-chat": "active", "tester-chat": "idle"}])
        dead.process.wait.assert_called_once()
        dead.process.stdout.close.assert_called_once()

    def test_concurrent_connection_updates_are_serialized(self):
        barrier = threading.Barrier(8)
        errors = []

        def record(index):
            try:
                connection = self.connection(
                    r"\\.\pipe\codex-app-tools-shared", self.node_a,
                    f"management-{index}")
                barrier.wait()
                update_connection(self.state, connection)
            except Exception as error:  # test collects worker failures in the main thread
                errors.append(error)

        workers = [threading.Thread(target=record, args=(index,)) for index in range(8)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join()

        self.assertEqual(errors, [])
        self.assertEqual(set(load_registry(self.state)["connections"]),
                         {f"management-{index}" for index in range(8)})

    def test_deleted_runtime_degrades_health_immediately_and_role_is_not_online(self):
        connection = self.connection(r"\\.\pipe\codex-app-tools-A", self.node_a, "management")
        self.bind_codex_roles(connection)
        self.node_a.unlink()
        health = self.broker.call("health", {})
        self.assertTrue(health["degraded"])
        self.assertEqual({item["state"] for item in
                          health["transports"]["codex_app_tools"]["roles"]}, {"runtime_missing"})
        roles = self.broker.call("roles", {})["projects"][0]["roles"]
        leader = next(item for item in roles if item["role"] == "leader")
        self.assertFalse(leader["online"])
        self.assertEqual(leader["connection_status"], "runtime_missing")
        session = next(item for item in leader["sessions"] if item["id"] == "desktop:leader-chat")
        self.assertFalse(session["online"])

    def test_failed_result_wakeup_keeps_one_stable_retry_and_attention_count(self):
        connection = self.connection(r"\\.\pipe\codex-app-tools-A", self.node_a, "management")
        self.bind_codex_roles(connection)
        payload = {"prompt": "check inbox", "kind": "agent_chat_wakeup",
                   "event_type": "result", "notify": False}
        task_id, duplicate = self.broker.store.enqueue(
            "agent-chat", "demo.leader", "agentchat:event-1", payload)
        self.assertFalse(duplicate)
        claimed = self.broker.store.claim("demo.leader")
        self.assertEqual(claimed["id"], task_id)
        self.broker.store.requeue_wakeup(task_id, {
            "error": "pipe_missing", "retryable": True,
            "needs_attention": True, "unnotified": True}, 0)
        retried = self.broker.store.task_by_key("agent-chat", "agentchat:event-1")
        self.assertEqual(retried["id"], task_id)
        self.assertEqual(retried["state"], "queued")
        self.assertEqual(self.broker.store.count_tasks_by_key_prefix(
            "agent-chat", "agentchat:event-1"), 1)
        health = self.broker.call("health", {})
        leader = next(item for item in health["transports"]["codex_app_tools"]["roles"]
                      if item["agent"] == "demo.leader")
        self.assertEqual(leader["pending_result_wakeups"], 1)
        self.assertEqual(leader["needs_attention"], 1)


if __name__ == "__main__":
    unittest.main()
