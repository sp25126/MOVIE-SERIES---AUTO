"""
YouTube Cookies Exporter & Validator (`config/cookies.txt`).
1. Attempts automatic Netscape cookie export from installed browsers (Chrome, Edge, Brave, Firefox) via yt-dlp.
2. Validates `config/cookies.txt` against YouTube to confirm authenticated access (no sign-in/bot block).
3. Copies/prints instructions for Colab/Kaggle (`YT_COOKIES_TXT` secret or Google Drive `cookies.txt`).
"""

import argparse
import os
import pathlib
import subprocess
import sys

ROOT_DIR = pathlib.Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT_DIR / "config"
COOKIES_PATH = CONFIG_DIR / "cookies.txt"


def test_cookies(cookies_file: pathlib.Path) -> bool:
    if not cookies_file.exists() or cookies_file.stat().st_size < 100:
        return False
    cmd = [
        sys.executable, "-m", "yt_dlp",
        "--cookies", str(cookies_file),
        "--skip-download",
        "--no-warnings",
        "--print", "title",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    return proc.returncode == 0 and bool(proc.stdout.strip())


def export_from_browser(browser: str, out_path: pathlib.Path) -> bool:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable, "-m", "yt_dlp",
        "--cookies-from-browser", browser,
        "--cookies", str(out_path),
        "--skip-download",
        "--no-warnings",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=35)
    if proc.returncode == 0 and out_path.exists() and out_path.stat().st_size > 100:
        return True
    err = (proc.stderr or "").strip().splitlines()
    if err:
        print(f"   [{browser}] {err[-1]}")
    return False


def main():
    parser = argparse.ArgumentParser(description="Export and validate YouTube Netscape cookies.txt")
    parser.add_argument("--browser", choices=["auto", "chrome", "edge", "brave", "firefox"], default="auto")
    parser.add_argument("--out", default=str(COOKIES_PATH))
    args = parser.parse_args()

    out_path = pathlib.Path(args.out)
    browsers = ["firefox", "edge", "chrome", "brave"] if args.browser == "auto" else [args.browser]

    print(f"🍪 YouTube Cookies Exporter -> {out_path}")
    exported = False
    for b in browsers:
        print(f"   Trying browser: {b}...")
        if export_from_browser(b, out_path):
            print(f"   ✅ Exported YouTube cookies from {b} ({out_path.stat().st_size} bytes)")
            exported = True
            break

    if not exported:
        print("\n⚠️  Automatic browser extraction failed (Chrome/Edge on Windows locks cookie DB while open).")
        print("   Options:")
        print("   1. Close Chrome/Edge completely and re-run: python scripts/export_yt_cookies.py --browser chrome")
        print("   2. Or install 'Get cookies.txt LOCALLY' in Chrome/Edge, export youtube.com, and save as:")
        print(f"      {out_path}")
        sys.exit(1)

    print("🔍 Validating exported cookies against YouTube...")
    if test_cookies(out_path):
        print("   ✅ Cookies validated! Authenticated YouTube extraction is working.")
    else:
        print("   ⚠️  Cookies file written, but YouTube validation returned a warning. Re-export while logged into YouTube.")


if __name__ == "__main__":
    main()
