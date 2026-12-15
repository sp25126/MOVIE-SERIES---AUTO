import json
import pathlib

cell_source = """#@title 🎬 Otaku AI Viral Shorts Studio — All-in-One Master Single Cell
#@markdown **Run this single cell to produce full-uncut view-ranked shorts across all 4 pillars, upload to YouTube, and audit blocked videos.**

RUN_MODE = "All 4 Categories Daily Batch" #@param ["All 4 Categories Daily Batch", "Cinema Solo", "TV Series Solo", "The Mentalist Solo", "Song Trends Solo", "Check Blocked Channel Videos Only", "Dry Run Scout & Verify Only"]
FULL_UNCUT_EDITS = True #@param {type:"boolean"}
CLIP_DURATION_SEC = 0 #@param {type:"integer"}
USE_GPU_NVENC = True #@param {type:"boolean"}
DUAL_ENGINE_COPYRIGHT_SHIELD = True #@param {type:"boolean"}
DUAL_MODEL_HARVESTER = True #@param {type:"boolean"}
UPLOAD_TO_YOUTUBE = True #@param {type:"boolean"}
CHECK_BLOCKED_VIDEOS = True #@param {type:"boolean"}
MOUNT_GOOGLE_DRIVE = True #@param {type:"boolean"}
DRIVE_STUDIO_DIR = "/content/drive/MyDrive/OtakuStudio" #@param {type:"string"}
ENABLE_IDE_BRIDGE = True #@param {type:"boolean"}
AUTO_DISCONNECT_AFTER_BATCH = False #@param {type:"boolean"}
YT_TOKEN_JSON = "" #@param {type:"string"}
YT_COOKIES_TXT = "" #@param {type:"string"}
GEMINI_API_KEY = "" #@param {type:"string"}

# ==============================================================================
# PHASE 1: ENVIRONMENT, REPO SYNC & HARDWARE ACCELERATION SETUP
# ==============================================================================
import os, sys, subprocess, shutil, pathlib, json, time
from IPython.display import Image as IPImage, display

CLIP_DURATION_SEC = 0 if FULL_UNCUT_EDITS else int(CLIP_DURATION_SEC or 18)

print("⚡ [1/7] Initializing Environment & Hardware Acceleration...")
os.environ["DEBIAN_FRONTEND"] = "noninteractive"
os.environ["HF_DATASETS_TRUST_REMOTE_CODE"] = "1"
os.environ["TRANSFORMERS_TRUST_REMOTE_CODE"] = "1"
os.environ["OTAKU_DRIVE_DIR"] = DRIVE_STUDIO_DIR
os.environ["DUAL_ENGINE_COPYRIGHT_SHIELD"] = "1" if DUAL_ENGINE_COPYRIGHT_SHIELD else "0"
os.environ["DUAL_MODEL_HARVESTER"] = "1" if DUAL_MODEL_HARVESTER else "0"
if GEMINI_API_KEY and GEMINI_API_KEY.strip():
    os.environ["GEMINI_API_KEY"] = GEMINI_API_KEY.strip()
if YT_TOKEN_JSON and YT_TOKEN_JSON.strip():
    os.environ["YT_TOKEN_JSON"] = YT_TOKEN_JSON.strip()
if YT_COOKIES_TXT and YT_COOKIES_TXT.strip():
    os.environ["YT_COOKIES_TXT"] = YT_COOKIES_TXT.strip()

# 1a. GPU & NVENC Check
gpu_ok = False
try:
    smi = subprocess.run(["nvidia-smi"], capture_output=True, text=True)
    if smi.returncode == 0:
        for line in smi.stdout.splitlines()[:8]:
            if any(k in line for k in ["Tesla", "T4", "NVIDIA-SMI", "Driver"]):
                print(f"   🚀 GPU Active: {line.strip()}")
        gpu_ok = True
except Exception:
    pass

if not gpu_ok:
    print("   ℹ️  Running in CPU Mode (multi-threaded libx264).")

# 1b. Sync GitHub Repository into /content/otaku & START MCP BRIDGE FIRST
REPO_URL = "https://github.com/sp25126/MOVIE-SERIES---AUTO.git"
if os.path.exists("/content") or os.path.exists("/kaggle"):
    repo_dir = pathlib.Path("/content/otaku")
    if not (repo_dir / ".git").exists():
        print(f"   📥 Cloning studio repository to {repo_dir}...")
        subprocess.run(["git", "clone", "-q", REPO_URL, str(repo_dir)], check=True)
    else:
        print(f"   🔄 Pulling latest studio updates in {repo_dir}...")
        subprocess.run(["git", "-C", str(repo_dir), "fetch", "-q", "origin"], check=False)
        subprocess.run(["git", "-C", str(repo_dir), "reset", "-q", "--hard", "origin/main"], check=False)
    os.chdir(str(repo_dir))

if not shutil.which("cloudflared") and (os.path.exists("/content") or os.path.exists("/kaggle")):
    subprocess.run("curl -sL https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 -o /usr/local/bin/cloudflared && chmod +x /usr/local/bin/cloudflared", shell=True)

if ENABLE_IDE_BRIDGE:
    try:
        if os.getcwd() not in sys.path:
            sys.path.insert(0, os.getcwd())
        import colab_bridge
        colab_bridge.start_bridge_in_background()
        time.sleep(2)
    except Exception as e:
        print(f"   Bridge start note: {e}")

# 1c. System packages + cloudflared
if not shutil.which("ffmpeg") or not shutil.which("node"):
    print("   Installing ffmpeg, fonts & system tools...")
    subprocess.run("apt-get update -qq && apt-get install -y -qq ffmpeg nodejs fonts-dejavu-core fonts-liberation >/dev/null 2>&1", shell=True)
if not shutil.which("cloudflared") and os.path.exists("/content"):
    subprocess.run("curl -sL https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 -o /usr/local/bin/cloudflared && chmod +x /usr/local/bin/cloudflared", shell=True)

# 1d. Python packages + bgutil PO-Token provider
subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--upgrade", "yt-dlp", "pytubefix", "bgutil-ytdlp-pot-provider", "opencv-python-headless", "pillow", "librosa", "soundfile", "pyyaml", "google-api-python-client", "google-auth-oauthlib"], check=False)

# 1d-2. Start bgutil PO-Token server & Ollama Dual-LLM on Colab
if os.path.exists("/content") and shutil.which("node"):
    pot_dir = pathlib.Path("/content/bgutil-ytdlp-pot-provider")
    if not pot_dir.exists():
        subprocess.run(["git", "clone", "-q", "--single-branch", "--branch", "1.2.2", "https://github.com/Brainicism/bgutil-ytdlp-pot-provider.git", str(pot_dir)], check=False)
        if (pot_dir / "server").exists():
            subprocess.run("cd /content/bgutil-ytdlp-pot-provider/server && npm ci --silent && npx tsc", shell=True, check=False)
    pot_entry = pot_dir / "server" / "build" / "main.js"
    if pot_entry.exists():
        subprocess.Popen(["node", str(pot_entry)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print("   🔑 PO-Token server started on 127.0.0.1:4416")

if os.path.exists("/content") and DUAL_MODEL_HARVESTER and gpu_ok:
    _ol = shutil.which("ollama")
    if not _ol:
        subprocess.run("apt-get install -y -qq zstd pciutils >/dev/null 2>&1; curl -fsSL https://ollama.com/install.sh | sh >/dev/null 2>&1", shell=True, check=False)
        _ol = shutil.which("ollama") or ("/usr/local/bin/ollama" if os.path.exists("/usr/local/bin/ollama") else None)
    if _ol:
        subprocess.Popen([_ol, "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(2)
        subprocess.run([_ol, "pull", "qwen2.5vl:7b"], check=False)
        subprocess.run([_ol, "pull", "minicpm-v:8b"], check=False)
        print("   🧠 Dual-LLM Vision Models Ready (qwen2.5vl:7b + minicpm-v:8b)")

# 1e. Configure NVENC encoder
res_enc = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True)
if "h264_nvenc" in res_enc.stdout and gpu_ok and USE_GPU_NVENC:
    print("   ⚡ Hardware NVENC Encoder ACTIVE (4-6s per short)!")
    os.environ["USE_GPU_NVENC"] = "1"
else:
    print("   ⚙️  Software CPU Encoder ACTIVE (libx264 veryfast).")
    os.environ["USE_GPU_NVENC"] = "0"

# 1f. Load YouTube token & cookies.txt from Kaggle/Colab Secrets or Drive if not pasted in form
if not os.environ.get("YT_TOKEN_JSON") and not pathlib.Path("config/youtube_token.json").exists():
    try:
        from kaggle_secrets import UserSecretsClient
        tok = UserSecretsClient().get_secret("YT_TOKEN_JSON")
        if tok:
            os.environ["YT_TOKEN_JSON"] = tok
            print("   🔑 Loaded YT_TOKEN_JSON from Kaggle Secrets.")
    except Exception:
        pass
    try:
        from google.colab import userdata
        tok = userdata.get("YT_TOKEN_JSON")
        if tok:
            os.environ["YT_TOKEN_JSON"] = tok
            print("   🔑 Loaded YT_TOKEN_JSON from Colab Secrets.")
    except Exception:
        pass

if not os.environ.get("YT_COOKIES_TXT") and not pathlib.Path("config/cookies.txt").exists():
    for _sec_fn in (
        lambda: __import__("kaggle_secrets").UserSecretsClient().get_secret("YT_COOKIES_TXT"),
        lambda: __import__("google.colab.userdata", fromlist=["userdata"]).get("YT_COOKIES_TXT"),
    ):
        try:
            ck = _sec_fn()
            if ck:
                os.environ["YT_COOKIES_TXT"] = ck
                print("   🍪 Loaded YT_COOKIES_TXT from Secrets.")
                break
        except Exception:
            pass
    if os.environ.get("YT_COOKIES_TXT"):
        pathlib.Path("config").mkdir(parents=True, exist_ok=True)
        pathlib.Path("config/cookies.txt").write_text(os.environ["YT_COOKIES_TXT"], encoding="utf-8")

# Interactive 1-click upload in Colab if cookies.txt is still missing
if os.path.exists("/content") and not pathlib.Path("config/cookies.txt").exists():
    _dc_check = pathlib.Path(DRIVE_STUDIO_DIR) / "config" / "cookies.txt"
    if not _dc_check.exists():
        try:
            from google.colab import files
            print("   🍪 Upload config/cookies.txt once (auto-saves to Google Drive for future runs):")
            uploaded = files.upload()
            for fname, data in uploaded.items():
                pathlib.Path("config").mkdir(parents=True, exist_ok=True)
                pathlib.Path("config/cookies.txt").write_bytes(data)
                if MOUNT_GOOGLE_DRIVE and pathlib.Path("/content/drive/MyDrive").exists():
                    _dc_check.parent.mkdir(parents=True, exist_ok=True)
                    _dc_check.write_bytes(data)
                    print(f"   ☁️ Saved {fname} to Google Drive ({_dc_check})")
                break
        except Exception:
            pass

# ==============================================================================
# PHASE 2: PERSISTENT MEMORY & STATE MERGE
# ==============================================================================
print("\\n💾 [2/7] Synchronizing Persistent Memory & Cloud Storage...")
local_state = pathlib.Path("state")
local_out = pathlib.Path("output")
local_input = pathlib.Path("input")
local_temp = pathlib.Path("temp")
for d in (local_state, local_out, local_input, local_temp):
    d.mkdir(parents=True, exist_ok=True)

history_file = local_state / "used_history.json"
drive_studio = pathlib.Path(DRIVE_STUDIO_DIR)

def _load_json_safe(p):
    if p.exists():
        try:
            with open(p, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}

local_h = _load_json_safe(history_file)
drive_h = {}

if MOUNT_GOOGLE_DRIVE and os.path.exists("/content"):
    try:
        from google.colab import drive
        drive.mount("/content/drive")
        drive_state = drive_studio / "state"
        drive_out = drive_studio / "output"
        drive_state.mkdir(parents=True, exist_ok=True)
        drive_out.mkdir(parents=True, exist_ok=True)
        drive_hist = drive_state / "used_history.json"
        if drive_hist.exists():
            drive_h = _load_json_safe(drive_hist)
            print(f"   📂 Loaded persistent used_history.json from Google Drive ({drive_hist.stat().st_size} bytes)")
        drive_cookies = drive_studio / "config" / "cookies.txt"
        if drive_cookies.exists() and not pathlib.Path("config/cookies.txt").exists():
            pathlib.Path("config").mkdir(parents=True, exist_ok=True)
            shutil.copy(drive_cookies, "config/cookies.txt")
            print(f"   🍪 Synced YouTube cookies.txt from Google Drive ({drive_cookies.stat().st_size} bytes)")
        for _cred_name in ("youtube_token.json", "client_secret.json"):
            _dc = drive_studio / "config" / _cred_name
            if _dc.exists() and not pathlib.Path("config", _cred_name).exists():
                pathlib.Path("config").mkdir(parents=True, exist_ok=True)
                shutil.copy(_dc, pathlib.Path("config", _cred_name))
                print(f"   🔑 Synced {_cred_name} from Google Drive")
    except Exception as e:
        print(f"   ⚠️  Drive mount skipped ({e}). Using local session storage.")

merged_ids = sorted(set(local_h.get("used_clip_ids", [])) | set(drive_h.get("used_clip_ids", [])))
merged_titles = sorted(set(local_h.get("used_titles", [])) | set(drive_h.get("used_titles", [])))
merged_creators = {}
for cat in ("cinema", "tv_series", "mentalist", "song_trends"):
    c_list = list(local_h.get("recent_creators_by_cat", {}).get(cat, []))
    for c in drive_h.get("recent_creators_by_cat", {}).get(cat, []):
        if c not in c_list:
            c_list.append(c)
    merged_creators[cat] = c_list

h = {"used_clip_ids": merged_ids, "used_titles": merged_titles, "recent_creators_by_cat": merged_creators}
with open(history_file, "w", encoding="utf-8") as f:
    json.dump(h, f, indent=2)

print(f"   🧠 Merged Memory Ready: {len(merged_ids)} used clip IDs, {len(merged_titles)} past titles registered.")

# ==============================================================================
# PHASE 3: PRODUCTION DASHBOARD
# ==============================================================================
print(f"\\n🎛️ [3/7] Production Dashboard Active:")
print(f"   • Working Directory: {os.getcwd()}")
print(f"   • Run Mode: {RUN_MODE}")
print(f"   • Edit Pacing: {'FULL UNCUT EDITS (No Trimming)' if FULL_UNCUT_EDITS else f'{CLIP_DURATION_SEC}s per segment'}")
print(f"   • Direct YouTube Upload: {UPLOAD_TO_YOUTUBE}")

if os.getcwd() not in sys.path:
    sys.path.insert(0, os.getcwd())
import batch_studio_orchestrator as studio

# ==============================================================================
# PHASE 4: EXECUTION, RENDERING & DIRECT UPLOAD
# ==============================================================================
rendered_videos = []

if RUN_MODE == "Check Blocked Channel Videos Only":
    print("\\n🛡️ [4/7] Skipping rendering — scanning channel for blocked videos...")

elif RUN_MODE == "Dry Run Scout & Verify Only":
    print("\\n🔍 [4/7] Running Dynamic Scout Dry-Run across all 4 categories...")
    for cat, q in [
        ("cinema", ["Interstellar 4k edit #shorts"]),
        ("tv_series", ["Breaking Bad 4k edit #shorts"]),
        ("mentalist", ["Patrick Jane 4k edit #shorts"]),
        ("song_trends", ["After Dark edit 4k #shorts"])
    ]:
        cands = studio.scout_youtube_candidates(q, category=cat, min_views=20000)
        if cands:
            top = cands[0]
            print(f"   [{cat.upper()}] Found {len(cands)} candidates. Top: '{top['title']}' ({top['views']:,} views) by {top['creator']}")

else:
    print("\\n🚀 [4/7] Producing Full-Uncut View-Ranked Master Shorts...")
    if RUN_MODE == "All 4 Categories Daily Batch":
        for name, fn in [
            ("Cinema", studio.produce_cinema_short),
            ("TV Series", studio.produce_tv_series_short),
            ("The Mentalist", studio.produce_mentalist_short),
            ("Song Trends", studio.produce_song_trend_short),
        ]:
            print(f"   --- Category: {name} ---")
            v = fn(clip_dur=CLIP_DURATION_SEC, full_uncut=FULL_UNCUT_EDITS, auto_upload=UPLOAD_TO_YOUTUBE)
            if v:
                rendered_videos.append((name, v))
    elif RUN_MODE == "Cinema Solo":
        v = studio.produce_cinema_short(clip_dur=CLIP_DURATION_SEC, full_uncut=FULL_UNCUT_EDITS, auto_upload=UPLOAD_TO_YOUTUBE)
        if v: rendered_videos.append(("Cinema", v))
    elif RUN_MODE == "TV Series Solo":
        v = studio.produce_tv_series_short(clip_dur=CLIP_DURATION_SEC, full_uncut=FULL_UNCUT_EDITS, auto_upload=UPLOAD_TO_YOUTUBE)
        if v: rendered_videos.append(("TV Series", v))
    elif RUN_MODE == "The Mentalist Solo":
        v = studio.produce_mentalist_short(clip_dur=CLIP_DURATION_SEC, full_uncut=FULL_UNCUT_EDITS, auto_upload=UPLOAD_TO_YOUTUBE)
        if v: rendered_videos.append(("The Mentalist", v))
    elif RUN_MODE == "Song Trends Solo":
        v = studio.produce_song_trend_short(clip_dur=CLIP_DURATION_SEC, full_uncut=FULL_UNCUT_EDITS, auto_upload=UPLOAD_TO_YOUTUBE)
        if v: rendered_videos.append(("Song Trends", v))

    print(f"\\n✨ Master shorts produced: {len(rendered_videos)}")

# ==============================================================================
# PHASE 5: INLINE PROOF SHEET GALLERY
# ==============================================================================
print("\\n📸 [5/7] Visual Proof Sheets:")
proofs = sorted(pathlib.Path("output").glob("*_proof.jpg"))
for p in proofs:
    print(f"🎬 Contact Sheet: {p.name}")
    try:
        display(IPImage(filename=str(p), width=540))
    except Exception:
        pass

# ==============================================================================
# PHASE 6: SCHEDULE QUEUE & BLOCKED CHANNEL VIDEOS AUDIT
# ==============================================================================
print("\\n📅 [6/7] Scheduled Queue & Direct YouTube Links:")
for m in sorted(pathlib.Path("output").glob("*_metadata.json")):
    try:
        with open(m, "r", encoding="utf-8") as f:
            d = json.load(f)
        sched = d.get("scheduled_human") or d.get("scheduled_time")
        url = d.get("youtube_url") or "(Not uploaded yet)"
        print(f"   • {sched} | {d.get('title')} -> {url}")
    except Exception:
        pass

if CHECK_BLOCKED_VIDEOS:
    print("\\n🛡️ Scanning YouTube Channel for Blocked / Violation Videos...")
    rep = studio.check_blocked_channel_videos(max_videos=200)
    print(f"   Scanned {rep.get('scanned', 0)} videos:")
    print(f"   🚫 Globally Blocked / Rejected ({len(rep.get('global_blocks', []))}):")
    for b in rep.get("global_blocks", []):
        print(f"      - {b['url']} | {b['title']} (blocked in {b['blockedRegionsCount']} regions, reason={b['rejectionReason'] or 'copyright/policy'})")
    print(f"   ⚠️  Partial Region Blocks ({len(rep.get('partial_blocks', []))}):")
    for b in rep.get("partial_blocks", [])[:10]:
        print(f"      - {b['url']} | {b['title']} (blocked in {b['blockedRegionsCount']} regions)")

# ==============================================================================
# PHASE 7: SESSION TEARDOWN & AUTO-DISCONNECT
# ==============================================================================
print("\\n⚡ [7/7] Session Teardown:")

if AUTO_DISCONNECT_AFTER_BATCH and len(rendered_videos) > 0:
    print("   💤 Auto-disconnect enabled. Unassigning GPU runtime in 10s...")
    time.sleep(10)
    try:
        from google.colab import runtime
        runtime.unassign()
    except Exception:
        pass
else:
    print("   ✅ Studio session complete.")
"""

notebook = {
    "cells": [
        {
            "cell_type": "markdown",
            "metadata": {},
            "source": [
                "# 🎬 Otaku AI Viral Shorts Studio (Single-Cell All-in-One)\n",
                "\n",
                "**Master Full-Uncut YouTube Shorts Ranking Engine with Free T4 GPU Acceleration**\n",
                "- Plays **full uncut edits** (`FULL_UNCUT_EDITS = True`)\n",
                "- Generates **Title, Description & 3-Tier Hashtags** (Related + Broad Viral + Live Trending)\n",
                "- Uploads & schedules directly to YouTube (`UPLOAD_TO_YOUTUBE = True`)\n",
                "- Scans your channel for **blocked / policy-restricted videos** (`CHECK_BLOCKED_VIDEOS = True`)\n"
            ]
        },
        {
            "cell_type": "code",
            "execution_count": None,
            "metadata": {},
            "outputs": [],
            "source": [line + "\n" for line in cell_source.splitlines()]
        }
    ],
    "metadata": {
        "accelerator": "GPU",
        "colab": {"gpuType": "T4", "provenance": []},
        "kernelspec": {"display_name": "Python 3", "name": "python3"},
        "language_info": {"name": "python"}
    },
    "nbformat": 4,
    "nbformat_minor": 0
}

with open("Otaku_Viral_Shorts_Studio.ipynb", "w", encoding="utf-8") as f:
    json.dump(notebook, f, indent=2)

print("Updated Otaku_Viral_Shorts_Studio.ipynb cleanly!")
