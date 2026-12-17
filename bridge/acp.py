"""One supervised ACP v1 turn in an existing CLI session."""
import json
import subprocess

from .session_clients import same_workspace


def acp_session(command, cwd, env, session, prompt=None, before_send=None):
    process = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    request_id = 0

    def send(message):
        process.stdin.write((json.dumps({"jsonrpc": "2.0", **message}) + "\n").encode("utf-8"))
        process.stdin.flush()

    def request(method, params, chunks=None):
        nonlocal request_id
        request_id += 1
        send({"id": request_id, "method": method, "params": params})
        count = 0
        while True:
            line = process.stdout.readline(2 * 1024 * 1024)
            count += len(line)
            if not line or not line.endswith(b"\n") or count > 32 * 1024 * 1024:
                raise ValueError("acp_stream_incomplete_or_too_large")
            message = json.loads(line)
            if "method" in message:
                if "id" in message:
                    if message["method"] == "session/request_permission":
                        send({"id": message["id"], "result": {"outcome": {"outcome": "cancelled"}}})
                    else:
                        send({"id": message["id"], "error": {"code": -32601, "message": "Unsupported client method"}})
                elif chunks is not None and message["method"] == "session/update":
                    event = message.get("params") or {}
                    update = event.get("update") or {}
                    content = update.get("content") or {}
                    if (event.get("sessionId") == session and update.get("sessionUpdate") == "agent_message_chunk"
                            and content.get("type") == "text" and isinstance(content.get("text"), str)):
                        chunks.append(content["text"])
            elif message.get("id") == request_id:
                if "error" in message or not isinstance(message.get("result"), dict):
                    raise ValueError("acp_request_failed: " + method)
                return message["result"]

    try:
        hello = request("initialize", {"protocolVersion": 1, "clientCapabilities": {},
                                       "clientInfo": {"name": "agents-chat", "version": "1"}})
        caps = hello.get("agentCapabilities") or {}
        if hello.get("protocolVersion") != 1 or caps.get("loadSession") is not True:
            raise ValueError("acp_load_session_unsupported")
        if "list" in (caps.get("sessionCapabilities") or {}):
            cursor = None
            for _ in range(100):
                listing = request("session/list", {"cwd": cwd, **({"cursor": cursor} if cursor else {})})
                if any(row.get("sessionId") == session and same_workspace(row.get("cwd"), cwd)
                       for row in listing.get("sessions", [])):
                    break
                cursor = listing.get("nextCursor")
                if not cursor:
                    raise ValueError("acp_session_missing_in_workspace")
            else:
                raise ValueError("acp_session_list_limit")
        request("session/load", {"sessionId": session, "cwd": cwd, "mcpServers": []})
        if prompt is None:
            return None
        before_send()
        chunks = []
        result = request("session/prompt", {"sessionId": session, "prompt": [{"type": "text", "text": prompt}]}, chunks)
        if result.get("stopReason") != "end_turn" or not "".join(chunks).strip():
            raise ValueError("acp_missing_completed_reply")
        return "".join(chunks).strip()
    finally:
        try:
            process.stdin.close()
        except BrokenPipeError:
            pass
        if process.poll() is None:
            process.kill()
        process.wait()
        process.stdout.close()
