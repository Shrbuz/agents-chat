"""Execute a bound provider turn inside the Hub runtime's supervised process tree."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

# Executed as a script with the role workspace as cwd, also in portable installations.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bridge.acp import acp_session
from bridge.session_clients import acp_command, loopback, notify_http, probe


def cli_reply(adapter, command, session, cwd, prompt_path):
    # Only the fixed instruction and attachment path are visible in the OS process list.
    instruction = "Read the attached Agents Chat message and respond to its task."
    if adapter == "zcode":
        args = ["--resume", session, "--cwd", cwd, "--mode", "plan", "--json",
                "--attach", str(prompt_path), "--prompt", instruction]
        # Keep raw provider output on disk with a bounded read, even on error.
        with tempfile.TemporaryFile() as out:
            result = subprocess.run(command + args, stdin=subprocess.DEVNULL, stdout=out, stderr=sys.stderr)
            if result.returncode or out.tell() > 2 * 1024 * 1024:
                raise ValueError("zcode_turn_failed")
            out.seek(0)
            reply = json.load(out)
        if (reply.get("sessionId") != session or not reply.get("turnId") or reply.get("error")
                or not isinstance(reply.get("response"), str) or not reply["response"].strip()):
            raise ValueError("zcode_missing_target_reply")
        return reply["response"]
    if adapter == "comate":
        args = ["run", "--conversation", session, "--cwd", cwd, "--mode", "Ask",
                "--disable-auto-approve", "--on-requires-action", "fail", "--display", "record-stream",
                "--attach-file", str(prompt_path), "-q", instruction]
        input_data = None
    else:
        args = ["run", "--attach", loopback(os.environ.get("AGENTS_CHAT_CODEARTS_URL", "http://127.0.0.1:4096")),
                "--session", session, "--manual", "--format", "json"]
        input_data = prompt_path.read_bytes()
    summary = ""
    finished = False
    # The parent enforces the wall clock and kills the entire process tree. Stream
    # per-line so a verbose provider cannot fill this worker's memory.
    with tempfile.TemporaryFile() as request:
        if input_data:
            request.write(input_data)
            request.seek(0)
        with subprocess.Popen(command + args, stdin=request, stdout=subprocess.PIPE,
                              stderr=sys.stderr, cwd=cwd) as child:
            try:
                total = 0
                while line := child.stdout.readline(2 * 1024 * 1024):
                    total += len(line)
                    if total > 16 * 1024 * 1024 or not line.endswith(b"\n"):
                        raise ValueError("provider_output_limit")
                    event = json.loads(line)
                    if adapter == "comate":
                        if event.get("type") == "Completed":
                            if event.get("conversationId") != session or event.get("status") != "ok":
                                raise ValueError("comate_turn_failed")
                            summary, finished = event.get("content"), True
                    else:
                        if event.get("type") == "error":
                            raise ValueError("codearts_turn_failed")
                        if event.get("type") in ("text", "step_finish"):
                            if event.get("sessionID") != session:
                                raise ValueError("codearts_session_mismatch")
                            part = event.get("part") or {}
                            if event["type"] == "text":
                                summary = part.get("text", "")
                            elif part.get("reason") == "stop":
                                finished = True
                if child.wait() or not finished or not isinstance(summary, str) or not summary.strip():
                    raise ValueError(adapter + "_missing_completed_reply")
            finally:
                if child.poll() is None:
                    child.kill()
    return summary


def main():
    config = json.loads(os.environ["AGENTS_CHAT_PROVIDER_TURN"])
    adapter, command, session = config["adapter"], config["command"], config["session"]
    cwd = str(Path.cwd())
    if config.get("probe"):
        if adapter in ("trae", "gemini"):
            acp_session(acp_command(adapter, command), cwd, os.environ, session)
        else:
            probe(adapter, command, session, cwd, os.environ)
        return
    run_dir = Path(config["run_dir"])
    prompt = sys.stdin.buffer.read().decode("utf-8")
    def mark_intent():
        with (run_dir / "provider-submitted").open("x", encoding="utf-8") as f:
            f.write(session)
            f.flush()
            os.fsync(f.fileno())

    if adapter in ("trae", "gemini"):
        message = acp_session(acp_command(adapter, command), cwd, os.environ, session, prompt, mark_intent)
    else:
        target = probe(adapter, command, session, cwd, os.environ)
        mark_intent()
        if adapter in ("lingma", "codebuddy"):
            message = notify_http(adapter, session, os.environ["AGENT_BRIDGE_TASK_ID"], prompt, *target)
        else:
            message = cli_reply(adapter, command, session, cwd, run_dir / "prompt.txt")
    print(json.dumps({"type":"result", "subtype":"success", "session_id":session, "result":message[:800]}))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc)[:240])
