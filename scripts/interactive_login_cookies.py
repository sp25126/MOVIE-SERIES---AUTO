"""
Interactive Local Login & Auto-Cookie Exporter (YouTube + Instagram + Facebook).
Opens a dedicated browser window (without needing to close your main Chrome/Edge)
so you can log in once, then automatically exports config/cookies.txt.
"""

import os
import pathlib
import shutil
import subprocess
import sys

ROOT_DIR = pathlib.Path(__file__).resolve().parent.parent
PROFILE_DIR = ROOT_DIR / "state" / ".login_browser_profile"
CONFIG_DIR = ROOT_DIR / "config"
OUT_COOKIES = CONFIG_DIR / "cookies.txt"


def find_browser() -> str | None:
    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    for p in candidates:
        if os.path.exists(p):
            return p
    return shutil.which("chrome") or shutil.which("msedge")


def main():
    exe = find_browser()
    if not exe:
        print("Could not find Chrome or Edge executable.")
        sys.exit(1)

    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    browser_flag = "edge" if "edge" in exe.lower() else "chrome"

    print("1. Opening a dedicated browser window for YouTube, Instagram, and Facebook...")
    print("2. Log in to your accounts in that window, then CLOSE that browser window when done.")
    cmd = [
        exe,
        f"--user-data-dir={PROFILE_DIR}",
        "--no-first-run",
        "https://www.youtube.com",
        "https://www.instagram.com",
        "https://www.facebook.com",
    ]
    subprocess.run(cmd)

    print("\nExporting cookies from your dedicated login profile...")
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    export_cmd = [
        sys.executable, "-m", "yt_dlp",
        "--cookies-from-browser", f"{browser_flag}:{PROFILE_DIR}",
        "--cookies", str(OUT_COOKIES),
        "--skip-download", "--no-warnings",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    ]
    proc = subprocess.run(export_cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if OUT_COOKIES.exists() and OUT_COOKIES.stat().st_size > 120:
        print(f"SUCCESS! Exported {OUT_COOKIES} ({OUT_COOKIES.stat().st_size} bytes)")
        auto_synced = False

        # 1. Auto-sync to Google Drive for Desktop if mounted locally on Windows
        for drive_root in (
            pathlib.Path(r"G:\My Drive"),
            pathlib.Path(r"H:\My Drive"),
            pathlib.Path(os.path.expandvars(r"%USERPROFILE%\Google Drive")),
            pathlib.Path(os.path.expandvars(r"%USERPROFILE%\Google Drive\My Drive")),
        ):
            if drive_root.exists():
                dest = drive_root / "OtakuStudio" / "config" / "cookies.txt"
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(OUT_COOKIES, dest)
                print(f"Auto-synced to Google Drive: {dest}")
                auto_synced = True
                break

        # 2. Auto-push directly to active Colab/Kaggle Bridge if connected
        bridge_file = ROOT_DIR / "state" / "colab_bridge_conn.json"
        if bridge_file.exists():
            try:
                import base64, json, urllib.request
                conn = json.loads(bridge_file.read_text(encoding="utf-8"))
                b_url = (conn.get("bridge_url") or "").rstrip("/")
                b_tok = conn.get("token") or ""
                if b_url and b_tok and "trycloudflare.com" in b_url:
                    b64 = base64.b64encode(OUT_COOKIES.read_bytes()).decode("ascii")
                    code = (
                        "import base64, pathlib, shutil\n"
                        "pathlib.Path('config').mkdir(parents=True, exist_ok=True)\n"
                        f"pathlib.Path('config/cookies.txt').write_bytes(base64.b64decode('{b64}'))\n"
                        "dp = pathlib.Path('/content/drive/MyDrive/OtakuStudio/config/cookies.txt')\n"
                        "if dp.parent.parent.exists():\n"
                        "    dp.parent.mkdir(parents=True, exist_ok=True)\n"
                        "    shutil.copy2('config/cookies.txt', dp)\n"
                        "print('COOKIES_SYNCED_TO_COLAB')\n"
                    )
                    req = urllib.request.Request(
                        f"{b_url}/exec",
                        data=json.dumps({"mode": "python", "code": code}).encode("utf-8"),
                        headers={"Content-Type": "application/json", "Authorization": f"Bearer {b_tok}"},
                    )
                    with urllib.request.urlopen(req, timeout=15) as resp:
                        out = json.loads(resp.read().decode("utf-8", errors="replace"))
                        if "COOKIES_SYNCED_TO_COLAB" in (out.get("stdout") or ""):
                            print("Auto-pushed cookies directly to live Colab runtime & Drive!")
                            auto_synced = True
            except Exception as e:
                print(f"Live Colab bridge sync skipped ({e})")

        if not auto_synced:
            print("Saved locally to config/cookies.txt (upload once to /MyDrive/OtakuStudio/config/cookies.txt if Drive Desktop isn't installed).")
    else:
        print("Export failed:", proc.stderr[-300:] if proc.stderr else "No cookies written.")


if __name__ == "__main__":
    main()
