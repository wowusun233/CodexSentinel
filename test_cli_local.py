"""Opt-in offline integration check. Run with the venv Python and --run-local-cli.

No test is registered with unittest discovery. Only fixture samples are used and
the native CLI runs in a child with a synthetic user environment.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time


def _stream(text, index):
    item = dict(id=f"msg_{index}", type="message", role="assistant", content=[],
                status="in_progress", phase="final_answer")
    response = dict(id=f"resp_{index}", object="response", created_at=int(time.time()),
                    status="in_progress", model="gpt-5.4", output=[])
    part = dict(type="output_text", text="", annotations=[])
    out = dict(output_index=0)
    content = dict(**out, item_id=item["id"], content_index=0)
    final_part = dict(part, text=text)
    message = dict(item, status="completed", content=[final_part])
    finished = dict(response, output=[message], status="completed",
                    usage=dict(input_tokens=20, output_tokens=12, total_tokens=32))
    events = [
        ("response.created", dict(response=response)),
        ("response.output_item.added", dict(**out, item=item)),
        ("response.content_part.added", dict(**content, part=part)),
        ("response.output_text.delta", dict(**content, delta=text)),
        ("response.output_text.done", dict(**content, text=text)),
        ("response.content_part.done", dict(**content, part=final_part)),
        ("response.output_item.done", dict(**out, item=message)),
        ("response.completed", dict(response=finished)),
    ]
    return b"".join(
        ("event: " + kind + "\ndata: " +
         json.dumps(dict(type=kind, sequence_number=i, **fields), ensure_ascii=False)
         + "\n\n").encode()
        for i, (kind, fields) in enumerate(events))


class FakeResponses(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        if self.path != "/v1/responses" or self.headers.get("Authorization"):
            self.server.rejected += 1
            return self.send_error(403)
        n = int(self.headers.get("Content-Length", "0"))
        if not 0 < n < 10_000_000:
            return self.send_error(400)
        req = json.loads(self.rfile.read(n))
        if req.get("model") != "gpt-5.4" or not req.get("stream"):
            return self.send_error(400)
        index = len(self.server.seen)
        if index >= len(self.server.replies):
            return self.send_error(409)
        self.server.seen.append((req["model"], (req.get("reasoning") or {}).get("effort")))
        body = _stream(self.server.replies[index], index)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()


def _fixture_child(exe):
    # Only run from the isolated environment created below.
    if os.environ.get("SENTINEL_TEST") != "local-fixture" or Path.cwd() != Path(os.environ["USERPROFILE"]):
        raise RuntimeError("Missing test environment")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import client
    import engine

    home = Path(os.environ["CODEX_HOME"])
    if home.parent != Path.cwd() or home.exists():
        raise RuntimeError("A fresh fixture home is required")
    home.mkdir()
    for key in ("LOCALAPPDATA", "APPDATA", "TEMP"):
        Path(os.environ[key]).mkdir(parents=True, exist_ok=True)
    marker = "sentinel-local-ok-本地"
    data = json.loads((engine.ROOT / "bank/check.json").read_bytes())
    with ThreadingHTTPServer(("127.0.0.1", 0), FakeResponses) as server:
        server.replies = [marker] + [row["text"] for row in data]
        server.seen = []
        server.rejected = 0
        base = f"http://127.0.0.1:{server.server_port}"
        for name in ("OPENAI_BASE_URL", "OPENAI_API_BASE", "CODEX_API_BASE_URL"):
            os.environ[name] = base + "/v1"
        os.environ["CHATGPT_BASE_URL"] = base
        for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
            os.environ[name] = base
        os.environ["NO_PROXY"] = "127.0.0.1"
        (home / "config.toml").write_text(f"""
model_provider = "sentinelmock"
cli_auth_credentials_store = "file"
check_for_update_on_startup = false
chatgpt_base_url = "{base}"
[model_providers.sentinelmock]
name = "Sentinel Offline"
base_url = "{base}/v1"
wire_api = "responses"
requires_openai_auth = false
supports_websockets = false
request_max_retries = 0
stream_max_retries = 0
[feedback]
enabled = false
[analytics]
enabled = false
[otel]
exporter = "none"
trace_exporter = "none"
""", encoding="utf8")
        if client.provider() != "sentinelmock":
            raise AssertionError("Unexpected provider")
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        cancel = threading.Event()
        timer = threading.Timer(50, cancel.set)
        timer.start()
        try:
            models = []
            reply = client.ask_cli(exe, "gpt-5.4", "low", "Fixture message.", None,
                                   cancel, models.append)
            if reply != marker or len(server.seen) != 1:
                raise AssertionError("CLI output mismatch")
            print("PASS client.ask_cli JSON/SSE + UTF-8, model metadata available:", bool(models))
            bank = engine.Bank(Path.cwd())
            target = engine.context("gpt-5.4", "low")
            result = engine.run("finger", target, bank, exe, None, cancel, print)
            if result.get("error"):
                raise RuntimeError(result["error"])
            if len(server.seen) != 4 or server.rejected or any(x[1] != "low" for x in server.seen):
                raise AssertionError("Unexpected request count, auth or effort")
            if result["valid"] != 3 or not result["prediction"] or not result["top"]:
                raise AssertionError("Dubias failed to score fixtures")
            print("PASS engine.run finger, valid samples:", result["valid"],
                  "local requests:", len(server.seen), "prediction:", result["prediction"])
        finally:
            timer.cancel()
            server.shutdown()
            thread.join()
            print("Loopback requests", len(server.seen), "rejected", server.rejected)


def _launch():
    exe = shutil.which("codex.exe")
    if not exe:
        raise SystemExit("codex.exe missing from PATH")
    with tempfile.TemporaryDirectory(prefix="sentinel-local-") as temp:
        work = Path(temp)
        win = os.environ["SystemRoot"]
        env = {
            "SystemRoot": win, "WINDIR": win,
            "PATH": str(Path(win) / "System32"), "SENTINEL_TEST": "local-fixture",
            "HOME": temp, "USERPROFILE": temp, "HOMEDRIVE": work.drive,
            "HOMEPATH": temp[len(work.drive):], "CODEX_HOME": str(work / "codex"),
            "LOCALAPPDATA": str(work / "local"), "APPDATA": str(work / "roaming"),
            "TMP": str(work / "tmp"), "TEMP": str(work / "tmp"),
        }
        proc = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", "-u",
                               str(Path(__file__).resolve()), "--fixture-child", exe],
                              cwd=temp, env=env, timeout=90)
        return proc.returncode


if __name__ == "__main__":
    if sys.argv[1:] == ["--run-local-cli"]:
        raise SystemExit(_launch())
    if len(sys.argv) == 3 and sys.argv[1] == "--fixture-child":
        _fixture_child(sys.argv[2])
    else:
        raise SystemExit("Use --run-local-cli to opt into the local CLI check")
