"""
Colab IDE Bridge Daemon (runs inside Google Colab / Kaggle runtime, zero third-party web deps).
Exposes secure HTTP endpoints over a free Cloudflare Quick Tunnel (`trycloudflare.com`)
so the local Antigravity MCP server (`colab_mcp_server.py`) can inspect GPU/VRAM, tail live logs,
diagnose VLM & harvester failures, pull rendered proof sheets, hot-reload git changes, and execute
Python/shell diagnostics directly inside the cloud runtime — just like a remote IDE.
"""

from __future__ import annotations

import base64
import io
import json
import os
import pathlib
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = pathlib.Path(__file__).resolve().parent
STATE_DIR = ROOT / "state"
STATE_DIR.mkdir(parents=True, exist_ok=True)
LIVE_LOG_PATH = STATE_DIR / "colab_live.log"


def attach_live_log_handler():
    """Attaches a root logging FileHandler so every module log lines up in state/colab_live.log."""
    import logging
    root_logger = logging.getLogger()
    for h in root_logger.handlers:
        if getattr(h, "_is_colab_bridge", False):
            return
    fh = logging.FileHandler(str(LIVE_LOG_PATH), encoding="utf-8")
    fh._is_colab_bridge = True  # type: ignore[attr-defined]
    fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
    root_logger.addHandler(fh)


def _handle_status() -> dict:
    gpu = "none"
    try:
        p = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.used,memory.total,utilization.gpu", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=5,
        )
        if p.returncode == 0 and p.stdout.strip():
            gpu = p.stdout.strip()
    except Exception:
        pass

    ollama_models = []
    try:
        import urllib.request
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=2) as r:
            ollama_models = [m.get("name") for m in json.loads(r.read()).get("models", [])]
    except Exception:
        pass

    git_sha = ""
    try:
        git_sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=str(ROOT), capture_output=True, text=True, timeout=3).stdout.strip()
    except Exception:
        pass

    usage = shutil.disk_usage(str(ROOT))
    return {
        "ok": True,
        "cwd": str(ROOT),
        "git_sha": git_sha,
        "gpu": gpu,
        "ollama_models": ollama_models,
        "disk_free_gb": round(usage.free / (1024 ** 3), 2),
        "log_bytes": LIVE_LOG_PATH.stat().st_size if LIVE_LOG_PATH.exists() else 0,
    }


def _handle_diagnose() -> dict:
    text = LIVE_LOG_PATH.read_text(encoding="utf-8", errors="replace") if LIVE_LOG_PATH.exists() else ""
    lines = text.splitlines()[-500:]
    return {
        "failed_downloads": [l for l in lines if "Failed (" in l or "Skipped unrelated" in l or "Skipped repeat" in l][-25:],
        "vlm_rejections": [l for l in lines if "1fps Reject" in l or "REJECTED" in l or "Pre-rejected" in l][-25:],
        "warnings_and_errors": [l for l in lines if "[WARNING]" in l or "[ERROR]" in l or "Traceback" in l or "CUDA out of memory" in l][-30:],
        "earshot_cuts": [l for l in lines if "[Earshot" in l][-15:],
        "rankings": [l for l in lines if "Rank #" in l][-15:],
    }


def _make_handler(token: str):
    class BridgeHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def _send_json(self, code: int, obj: dict):
            raw = json.dumps(obj).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _authorized(self) -> bool:
            auth = (self.headers.get("Authorization") or "").strip()
            if auth != f"Bearer {token}":
                self._send_json(401, {"error": "Invalid bridge bearer token"})
                return False
            return True

        def do_GET(self):
            if not self._authorized():
                return
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            path = parsed.path

            if path == "/status":
                self._send_json(200, _handle_status())
            elif path == "/logs":
                n = int((qs.get("lines") or ["120"])[0])
                if not LIVE_LOG_PATH.exists():
                    self._send_json(200, {"lines": 0, "text": "(no logs written yet)"})
                    return
                all_lines = LIVE_LOG_PATH.read_text(encoding="utf-8", errors="replace").splitlines()
                tail = all_lines[-max(1, min(n, 1000)):]
                self._send_json(200, {"lines": len(tail), "text": "\n".join(tail)})
            elif path == "/diagnose":
                self._send_json(200, _handle_diagnose())
            elif path == "/files":
                d = (qs.get("directory") or ["."])[0]
                target = (ROOT / d).resolve()
                if not target.exists() or not target.is_dir():
                    self._send_json(404, {"error": f"Directory not found: {d}"})
                    return
                items = [{"name": e.name, "is_dir": e.is_dir(), "size": e.stat().st_size if e.is_file() else 0} for e in sorted(target.iterdir())]
                self._send_json(200, {"directory": str(target), "items": items[:150]})
            elif path == "/read_file":
                fp = (qs.get("path") or [""])[0]
                max_b = int((qs.get("max_bytes") or ["40000"])[0])
                target = (ROOT / fp).resolve()
                if not target.exists() or not target.is_file():
                    self._send_json(404, {"error": f"File not found: {fp}"})
                    return
                raw = target.read_bytes()[:max_b]
                if target.suffix.lower() in (".jpg", ".jpeg", ".png"):
                    self._send_json(200, {"binary_b64": base64.b64encode(raw).decode("ascii"), "size": target.stat().st_size})
                else:
                    self._send_json(200, {"text": raw.decode("utf-8", errors="replace"), "size": target.stat().st_size})
            elif path == "/latest_proof_sheet":
                proofs = sorted((ROOT / "output").glob("*_proof.jpg"), key=lambda p: p.stat().st_mtime, reverse=True)
                if not proofs:
                    proofs = sorted((ROOT / "temp").glob("*proof*.jpg"), key=lambda p: p.stat().st_mtime, reverse=True)
                if not proofs:
                    self._send_json(404, {"error": "No rendered proof sheet found yet"})
                    return
                p = proofs[0]
                self._send_json(200, {"filename": p.name, "binary_b64": base64.b64encode(p.read_bytes()).decode("ascii")})
            else:
                self._send_json(404, {"error": f"Unknown endpoint: {path}"})

        def do_POST(self):
            if not self._authorized():
                return
            length = int(self.headers.get("Content-Length") or "0")
            body = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}

            if self.path == "/exec":
                code = body.get("code", "")
                mode = body.get("mode", "python")
                if mode == "shell":
                    proc = subprocess.run(code, shell=True, cwd=str(ROOT), capture_output=True, text=True, timeout=60)
                    self._send_json(200, {"rc": proc.returncode, "stdout": proc.stdout[-12000:], "stderr": proc.stderr[-4000:]})
                    return
                buf_out, buf_err = io.StringIO(), io.StringIO()
                ns = {"ROOT": ROOT, "__name__": "__colab_exec__"}
                try:
                    with redirect_stdout(buf_out), redirect_stderr(buf_err):
                        exec(compile(code, "<colab_mcp_exec>", "exec"), ns, ns)
                    self._send_json(200, {"rc": 0, "stdout": buf_out.getvalue()[-12000:], "stderr": buf_err.getvalue()[-4000:]})
                except Exception as e:
                    self._send_json(200, {"rc": 1, "stdout": buf_out.getvalue()[-6000:], "stderr": f"{type(e).__name__}: {e}\n{buf_err.getvalue()}"})
            elif self.path == "/pull_and_reload":
                p1 = subprocess.run(["git", "fetch", "origin", "main"], cwd=str(ROOT), capture_output=True, text=True, timeout=20)
                p2 = subprocess.run(["git", "reset", "--hard", "origin/main"], cwd=str(ROOT), capture_output=True, text=True, timeout=20)
                sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=str(ROOT), capture_output=True, text=True).stdout.strip()
                self._send_json(200, {"ok": p2.returncode == 0, "git_sha": sha, "output": (p1.stdout + p2.stdout).strip()})
            else:
                self._send_json(404, {"error": f"Unknown endpoint: {self.path}"})

    return BridgeHandler


def _ensure_cloudflared() -> str | None:
    cf = shutil.which("cloudflared") or ("/usr/local/bin/cloudflared" if os.path.exists("/usr/local/bin/cloudflared") else None)
    if cf:
        return cf
    if os.name == "posix":
        try:
            subprocess.run(
                "curl -fsSL https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 -o /usr/local/bin/cloudflared && chmod +x /usr/local/bin/cloudflared",
                shell=True, check=True, timeout=60,
            )
            return "/usr/local/bin/cloudflared"
        except Exception:
            pass
    return None


def start_bridge_in_background(port: int = 8765, use_tunnel: bool = True) -> dict:
    """Starts the stdlib HTTP IDE bridge in a daemon thread + optional free cloudflared quick tunnel."""
    attach_live_log_handler()
    token = os.environ.get("COLAB_BRIDGE_TOKEN", "").strip() or ("otaku_" + secrets.token_urlsafe(16))
    srv = ThreadingHTTPServer(("127.0.0.1", port), _make_handler(token))

    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()

    public_url = f"http://127.0.0.1:{port}"
    if use_tunnel:
        cf = _ensure_cloudflared()
        if cf:
            proc = subprocess.Popen(
                [cf, "tunnel", "--url", f"http://127.0.0.1:{port}", "--no-autoupdate"],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            )
            deadline = time.time() + 18
            while time.time() < deadline:
                line = proc.stdout.readline() if proc.stdout else ""
                m = re.search(r"https://[a-zA-Z0-9\-]+\.trycloudflare\.com", line)
                if m:
                    public_url = m.group(0)
                    break

    info = {"bridge_url": public_url, "token": token, "port": port}
    print("\n" + "=" * 66)
    print("🔌 COLAB IDE BRIDGE ACTIVE — Paste into Antigravity `colab_connect`:")
    print(f"   COLAB_BRIDGE_URL   = {public_url}")
    print(f"   COLAB_BRIDGE_TOKEN = {token}")
    print("=" * 66 + "\n", flush=True)
    return info


if __name__ == "__main__":
    start_bridge_in_background(use_tunnel=("--local" not in sys.argv))
    while True:
        time.sleep(60)
