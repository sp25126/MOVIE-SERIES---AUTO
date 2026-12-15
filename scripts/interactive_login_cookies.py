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
        print("Now upload config/cookies.txt to Google Drive: /MyDrive/OtakuStudio/config/cookies.txt")
    else:
        print("Export failed:", proc.stderr[-300:] if proc.stderr else "No cookies written.")


if __name__ == "__main__":
    main()
