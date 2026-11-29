"""
Antigravity Local MCP Server for Google Colab IDE Inspection & Control.
Run via stdio transport inside ~/.gemini/config/mcp_config.json.
Connects to `colab_bridge.py` running in Colab/Kaggle so the AI agent can inspect
GPU VRAM, live pipeline logs, VLM/Earshot failures, rendered proof sheets, and run diagnostics.
"""

from __future__ import annotations

import base64
import json
import os
import pathlib
from typing import Optional

import httpx
from mcp.server.fastmcp import FastMCP

ROOT = pathlib.Path(__file__).resolve().parent
CONN_FILE = ROOT / "state" / "colab_bridge_conn.json"

mcp = FastMCP("colab-studio")


def _load_conn() -> dict:
    url = os.environ.get("COLAB_BRIDGE_URL", "").strip().rstrip("/")
    tok = os.environ.get("COLAB_BRIDGE_TOKEN", "").strip()
    if url and tok:
        return {"bridge_url": url, "token": tok}
    if CONN_FILE.exists():
        try:
            data = json.loads(CONN_FILE.read_text(encoding="utf-8"))
            if data.get("bridge_url") and data.get("token"):
                return data
        except Exception:
            pass
    raise RuntimeError(
        "Colab bridge is not connected yet. Run `colab_bridge` in Colab and call `colab_connect(bridge_url, token)`."
    )


def _req(method: str, endpoint: str, **kwargs) -> dict:
    conn = _load_conn()
    headers = {"Authorization": f"Bearer {conn['token']}"}
    url = f"{conn['bridge_url'].rstrip('/')}{endpoint}"
    with httpx.Client(timeout=45.0) as client:
        r = client.request(method, url, headers=headers, **kwargs)
        r.raise_for_status()
        return r.json()


@mcp.tool()
def colab_connect(bridge_url: str, token: str) -> str:
    """Connects Antigravity MCP to a live Google Colab IDE Bridge tunnel and saves credentials."""
    CONN_FILE.parent.mkdir(parents=True, exist_ok=True)
    CONN_FILE.write_text(json.dumps({"bridge_url": bridge_url.strip().rstrip("/"), "token": token.strip()}, indent=2), encoding="utf-8")
    st = _req("GET", "/status")
    return json.dumps({"connected": True, **st}, indent=2)


@mcp.tool()
def colab_status() -> str:
    """Returns live Colab GPU VRAM usage, Ollama models, git commit SHA, and disk space."""
    return json.dumps(_req("GET", "/status"), indent=2)


@mcp.tool()
def colab_logs(lines: int = 100) -> str:
    """Reads the latest live pipeline logs from Google Colab."""
    data = _req("GET", "/logs", params={"lines": lines})
    return data.get("text", "")


@mcp.tool()
def colab_diagnose() -> str:
    """Scans live Colab logs and returns structured failures, VLM rejections, Earshot cuts, warnings, and rankings."""
    return json.dumps(_req("GET", "/diagnose"), indent=2)


@mcp.tool()
def colab_exec(code: str, mode: str = "python") -> str:
    """Executes Python ('python') or bash ('shell') directly inside the live Colab runtime like a remote IDE."""
    res = _req("POST", "/exec", json={"code": code, "mode": mode})
    return json.dumps(res, indent=2)


@mcp.tool()
def colab_list_files(directory: str = ".") -> str:
    """Lists files inside a directory in the Colab workspace (e.g. 'output', 'input', 'state')."""
    return json.dumps(_req("GET", "/files", params={"directory": directory}), indent=2)


@mcp.tool()
def colab_read_file(path: str) -> str:
    """Reads a text/JSON/log file directly from Colab."""
    res = _req("GET", "/read_file", params={"path": path})
    return res.get("text", f"(binary file, {res.get('size', 0)} bytes)")


@mcp.tool()
def colab_fetch_proof_sheet(local_dest: str = "temp/colab_latest_proof.jpg") -> str:
    """Downloads the latest rendered *_proof.jpg contact sheet from Colab so Antigravity can inspect it visually."""
    res = _req("GET", "/latest_proof_sheet")
    dest = (ROOT / local_dest).resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(base64.b64decode(res["binary_b64"]))
    return json.dumps({"saved_to": str(dest), "source_filename": res["filename"], "bytes": dest.stat().st_size}, indent=2)


@mcp.tool()
def colab_sync_code() -> str:
    """Pulls the latest GitHub origin/main fixes into the active Colab runtime without restarting GPU."""
    return json.dumps(_req("POST", "/pull_and_reload"), indent=2)


if __name__ == "__main__":
    mcp.run(transport="stdio")
