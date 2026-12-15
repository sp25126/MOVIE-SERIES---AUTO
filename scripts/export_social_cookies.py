"""
Auto Multi-Platform Cookies Fetcher & Validator (YouTube + Instagram + Facebook).
Exports Netscape-format cookies into:
  - config/cookies.txt     (Unified YouTube + Instagram + Facebook cookies for yt-dlp)
  - config/ig_cookies.txt  (Instagram-specific cookies)
  - config/fb_cookies.txt  (Facebook-specific cookies)
"""

import argparse
import pathlib
import subprocess
import sys
from typing import Dict, List

ROOT_DIR = pathlib.Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT_DIR / "config"

PLATFORM_PROBES: Dict[str, str] = {
    "youtube": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    "instagram": "https://www.instagram.com/",
    "facebook": "https://www.facebook.com/",
}


def export_platform_cookies(browser: str, platform: str, out_file: pathlib.Path) -> bool:
    out_file.parent.mkdir(parents=True, exist_ok=True)
    probe_url = PLATFORM_PROBES[platform]
    cmd = [
        sys.executable, "-m", "yt_dlp",
        "--cookies-from-browser", browser,
        "--cookies", str(out_file),
        "--skip-download",
        "--no-warnings",
        probe_url,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=35)
    # yt-dlp writes cookies even if instagram/facebook homepage isn't a video URL
    if out_file.exists() and out_file.stat().st_size > 120:
        return True
    err_lines = [l for l in (proc.stderr or "").splitlines() if "ERROR:" in l]
    if err_lines:
        print(f"   [{browser}/{platform}] {err_lines[-1]}")
    return False


def merge_netscape_cookies(files: List[pathlib.Path], dest: pathlib.Path) -> int:
    seen = set()
    lines = ["# Netscape HTTP Cookie File\n"]
    for fp in files:
        if not fp.exists():
            continue
        for raw in fp.read_text(encoding="utf-8", errors="replace").splitlines():
            s = raw.strip()
            if not s or s.startswith("#"):
                continue
            if s not in seen:
                seen.add(s)
                lines.append(s + "\n")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text("".join(lines), encoding="utf-8")
    return len(seen)


def validate_youtube_cookies(cookies_file: pathlib.Path) -> bool:
    if not cookies_file.exists() or cookies_file.stat().st_size < 120:
        return False
    cmd = [
        sys.executable, "-m", "yt_dlp",
        "--cookies", str(cookies_file),
        "--skip-download", "--no-warnings",
        "--print", "title",
        PLATFORM_PROBES["youtube"],
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    return proc.returncode == 0 and bool(proc.stdout.strip())


def main():
    parser = argparse.ArgumentParser(description="Auto YouTube + Instagram + Facebook Cookies Fetcher")
    parser.add_argument("--browser", choices=["auto", "firefox", "edge", "chrome", "brave"], default="auto")
    args = parser.parse_args()

    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    browsers = ["firefox", "edge", "chrome", "brave"] if args.browser == "auto" else [args.browser]

    yt_file = CONFIG_DIR / "yt_cookies.txt"
    ig_file = CONFIG_DIR / "ig_cookies.txt"
    fb_file = CONFIG_DIR / "fb_cookies.txt"
    unified_file = CONFIG_DIR / "cookies.txt"

    print("🍪 Auto Multi-Platform Cookies Fetcher (YouTube + Instagram + Facebook)")
    chosen_browser = None
    for b in browsers:
        print(f"   Trying browser: {b}...")
        if export_platform_cookies(b, "youtube", yt_file):
            chosen_browser = b
            break

    if not chosen_browser:
        print("\n⚠️  Browser cookie DB is locked (Chrome/Edge on Windows lock SQLite while open).")
        print("   1. Close Chrome/Edge completely and run: python scripts/export_social_cookies.py --browser chrome")
        print("   2. Or export via 'Get cookies.txt LOCALLY' for youtube.com + instagram.com + facebook.com -> config/cookies.txt")
        sys.exit(1)

    print(f"   ✅ YouTube cookies exported from {chosen_browser}")
    if export_platform_cookies(chosen_browser, "instagram", ig_file):
        print(f"   ✅ Instagram cookies exported -> {ig_file.name}")
    if export_platform_cookies(chosen_browser, "facebook", fb_file):
        print(f"   ✅ Facebook cookies exported -> {fb_file.name}")

    total_entries = merge_netscape_cookies([yt_file, ig_file, fb_file], unified_file)
    print(f"   📦 Unified {unified_file} written ({total_entries} cookie entries)")

    if validate_youtube_cookies(unified_file):
        print("   ✅ YouTube authenticated extraction validated!")
    else:
        print("   ⚠️  Cookies written, but YouTube validation returned a warning.")


if __name__ == "__main__":
    main()
