"""Provider session addressing and preflight for on-demand clients."""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

TRANSPORTS = {"codebuddy_web": "codebuddy", "codearts_attach": "codearts",
              "trae_acp": "trae", "gemini_acp": "gemini", "comate_resume": "comate",
              "lingma_cloud": "lingma", "zcode_resume": "zcode"}
NOTIFY_ONLY = {"codebuddy_web", "lingma_cloud"}
COMMANDS = {"codearts": "codearts", "trae": "traecli", "gemini": "gemini",
            "comate": "comatecli", "zcode": "zcode"}
NPM_BINS = {"gemini": ("@google/gemini-cli", "bundle/gemini.js"),
            "comate": ("@comate/comatecli", "bin/zulu-tui.mjs"),
            "codebuddy": ("@tencent-ai/codebuddy-code", "bin/codebuddy")}


def discover(adapter):
    name = COMMANDS.get(adapter, adapter)
    found = shutil.which(name)
    if found and Path(found).suffix.lower() not in (".ps1", ".cmd", ".bat"):
        return [found]
    if found and os.name == "nt" and adapter in ("codearts", "trae"):
        binary = Path("bin/codearts.exe") if adapter == "codearts" else Path("traex.exe")
        native = Path(found).resolve().parent / binary
        if native.is_file():
            return [str(native)]
    node = shutil.which("node")
    if node and adapter in NPM_BINS:
        roots = [Path(os.environ.get("APPDATA", "")) / "npm"]
        if found:
            roots.insert(0, Path(found).parent)
        for root in roots:
            candidate = root.joinpath("node_modules", *NPM_BINS[adapter])
            if candidate.is_file():
                return [node, str(candidate)]
    if node and adapter == "zcode" and os.name == "nt":
        entry = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "ZCode/resources/glm/zcode.cjs"
        if entry.is_file():
            return [node, str(entry)]
    return None


def loopback(value):
    url = urllib.parse.urlsplit(value or "")
    if (url.scheme != "http" or url.hostname not in {"127.0.0.1", "::1", "localhost"}
            or url.username is not None or url.password is not None or url.query or url.fragment
            or url.path not in ("", "/") or not url.port):
        raise ValueError("expected a loopback HTTP server URL with an explicit port")
    return value.rstrip("/")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def http_json(url, headers, payload=None):
    req = urllib.request.Request(url, headers=headers, data=None if payload is None else
                                 json.dumps(payload).encode("utf-8"))
    handlers = [NoRedirect()]
    if url.startswith("http://"):
        handlers.append(urllib.request.ProxyHandler({}))
    try:
        with urllib.request.build_opener(*handlers).open(req, timeout=8) as response:
            raw = response.read(1024 * 1024 + 1)
    except urllib.error.HTTPError as exc:
        raise ValueError(f"provider_http_{exc.code}") from None
    if len(raw) > 1024 * 1024:
        raise ValueError("provider_response_too_large")
    result = json.loads(raw)
    if not isinstance(result, dict):
        raise ValueError("invalid_provider_response")
    return result


def api_target(adapter, session, env):
    target = urllib.parse.quote(session, safe="")
    headers = {"Content-Type": "application/json"}
    if adapter == "lingma":
        token = env.get("QODER_PAT")
        if not token:
            raise ValueError("lingma_auth_required: configure QODER_PAT for the Hub")
        url = "https://api.qoder.com.cn/api/v1/forward/sessions/" + target
    else:
        base = loopback(env.get("AGENTS_CHAT_CODEBUDDY_URL"))
        url = base + "/api/v1/jobs/" + target
        headers["X-CodeBuddy-Request"] = "1"
        token = env.get("CODEBUDDY_GATEWAY_TOKEN")
    if token:
        headers["Authorization"] = "Bearer " + token
    return url, headers


def same_workspace(value, cwd):
    return isinstance(value, str) and Path(value).is_absolute() and Path(value).resolve() == Path(cwd).resolve()


def probe_http(adapter, session, cwd, env):
    url, headers = api_target(adapter, session, env)
    response = http_json(url, headers)
    if adapter == "lingma":
        if response.get("id") != session or response.get("type") != "session":
            raise ValueError("lingma_session_missing")
    else:
        job = (response.get("data") or {}).get("job") or {}
        if job.get("id") != session or not same_workspace(job.get("cwd"), cwd):
            raise ValueError("codebuddy_job_or_workspace_mismatch")
        if job.get("status") == "waiting" and job.get("waitingFor") not in ("input", "user_input", "user input"):
            raise ValueError("codebuddy_job_waiting_for_interaction")
        if job.get("alive") is not True or job.get("status") not in ("idle", "waiting"):
            raise ValueError("codebuddy_job_not_accepting_messages")
    return url, headers


def notify_http(adapter, session, task_id, prompt, url, headers):
    if adapter == "lingma":
        headers = dict(headers, **{"Idempotency-Key": task_id})
        events = http_json(url + "/events", headers, {"events": [
            {"type": "user.message", "content": prompt}]}).get("data")
        if (not isinstance(events, list) or len(events) != 1 or events[0].get("session_id") != session
                or events[0].get("type") != "user.message" or not events[0].get("id")):
            raise ValueError("lingma_event_receipt_missing")
        return "Lingma accepted event " + str(events[0]["id"])
    receipt = http_json(url + "/reply", headers, {"text": prompt, "bash": False}).get("data") or {}
    if receipt.get("delivered") is not True:
        raise ValueError("codebuddy_reply_saved_only" if receipt.get("saved") else "codebuddy_reply_unconfirmed")
    return "CodeBuddy delivered the notification to the live job."


def acp_command(adapter, command):
    return [*command, *(["--permission-mode", "default", "acp", "serve"] if adapter == "trae"
                        else ["--approval-mode", "default", "--acp"])]


def probe(adapter, command, session, cwd, env):
    if adapter in ("lingma", "codebuddy"):
        return probe_http(adapter, session, cwd, env)
    if adapter == "zcode":
        import sqlite3
        home = env.get("USERPROFILE" if os.name == "nt" else "HOME") or str(Path.home())
        storage = Path(env.get("ZCODE_STORAGE_DIR") or (Path(home) / ".zcode"))
        database = (storage / "cli" / "db" / "db.sqlite").resolve()
        try:
            conn = sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=2)
            try:
                row = conn.execute(
                    "SELECT directory FROM session WHERE id=? AND time_archived IS NULL "
                    "AND time_deleted IS NULL AND parent_id IS NULL", (session,)).fetchone()
            finally:
                conn.close()
        except sqlite3.Error:
            raise ValueError("zcode_session_index_unavailable") from None
        if not row or not same_workspace(row[0], cwd):
            raise ValueError("zcode_session_or_workspace_mismatch")
        return None
    if adapter == "codearts":
        server = urllib.parse.urlsplit(loopback(env.get("AGENTS_CHAT_CODEARTS_URL", "http://127.0.0.1:4096")))
        args = [*command, "export", session]
    elif adapter == "comate":
        args = [*command, "conv", "detail", session]
    else:
        raise ValueError("unknown_probe_adapter")
    # Session exports contain history. Keep it out of logs and RPC error messages.
    from tempfile import TemporaryFile
    with TemporaryFile() as out:
        rc = subprocess.run(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=out,
                            stderr=subprocess.DEVNULL, timeout=12, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if rc.returncode or out.tell() > 16 * 1024 * 1024:
            raise ValueError(adapter + "_session_probe_failed")
        out.seek(0)
        obj = json.load(out)
    if adapter == "codearts":
        info = obj.get("info") or {}
        actual, directory = info.get("id"), info.get("directory")
    else:
        info = obj.get("data") or {}
        actual, directory = info.get("conv_id"), info.get("workspace")
    if actual != session or not same_workspace(directory, cwd):
        raise ValueError(adapter + "_session_or_workspace_mismatch")
    if adapter == "codearts":
        try:
            with socket.create_connection((server.hostname, server.port), timeout=3):
                pass
        except OSError:
            raise ValueError("codearts_attach_service_offline") from None


def check_binding(endpoint, transport, session):
    """Prove a provider can resolve this exact target before changing the role."""
    from .runtime import ProcessTree
    config = {"adapter": TRANSPORTS[transport], "command": endpoint["command"], "session": session, "probe": True}
    env = {**os.environ, **endpoint.get("env", {}), "AGENTS_CHAT_PROVIDER_TURN": json.dumps(config)}
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.Popen([sys.executable, str(Path(__file__).with_name("provider_turn.py"))],
                            cwd=endpoint["cwd"], env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                            creationflags=flags, start_new_session=os.name != "nt")
    try:
        tree = ProcessTree(proc)
    except Exception:
        proc.kill()
        proc.wait()
        proc.stderr.close()
        raise
    try:
        _, err = proc.communicate(timeout=22)
        if proc.returncode:
            raise ValueError(err.decode("utf-8", errors="replace").strip()[:240] or "provider_probe_failed")
    except subprocess.TimeoutExpired:
        raise ValueError("provider_probe_timeout") from None
    finally:
        tree.close()
        proc.stderr.close()
