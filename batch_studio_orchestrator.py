"""
Otaku Studio 4-Category Master Orchestrator
Automates all 4 pillars with zero-repeat memory, vision/white-canvas QA, view-ranked sorting, and schedule queueing.
"""

import json
import logging
import os
import pathlib
import subprocess
import time
from typing import Dict, List, Optional, Tuple

import cv2
from PIL import Image

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("BatchStudio")

ROOT_DIR = pathlib.Path(__file__).resolve().parent
STATE_DIR = ROOT_DIR / "state"
OUTPUT_DIR = ROOT_DIR / "output"
INPUT_DIR = ROOT_DIR / "input"
TEMP_DIR = ROOT_DIR / "temp"

for d in (STATE_DIR, OUTPUT_DIR, INPUT_DIR, TEMP_DIR):
    d.mkdir(parents=True, exist_ok=True)

HISTORY_FILE = STATE_DIR / "used_history.json"


def load_history() -> dict:
    if HISTORY_FILE.exists():
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "used_clip_ids": [],
        "used_titles": [],
        "recent_creators_by_cat": {
            "cinema": [],
            "tv_series": [],
            "mentalist": [],
            "song_trends": []
        }
    }


def save_history(history: dict) -> None:
    try:
        with open(HISTORY_FILE, "w", encoding="utf-8") as f:
            json.dump(history, f, indent=2)
        # Also sync to Colab Google Drive if mounted
        drive_root = pathlib.Path(os.environ.get("OTAKU_DRIVE_DIR", "/content/drive/MyDrive/OtakuStudio"))
        drive_history = drive_root / "state" / "used_history.json"
        if drive_history.parent.exists():
            with open(drive_history, "w", encoding="utf-8") as f:
                json.dump(history, f, indent=2)
    except Exception as e:
        logger.warning(f"Failed to persist history: {e}")


def is_clip_used(vid: str, history: dict) -> bool:
    used = set(history.get("used_clip_ids", []))
    return vid in used or f"yt_{vid}" in used


def is_creator_recent(creator: str, cat: str, history: dict) -> bool:
    recent = [c.lower() for c in history.get("recent_creators_by_cat", {}).get(cat, [])]
    return any(r in creator.lower() for r in recent[-3:]) if recent else False


def _get_yt_cookies_args() -> List[str]:
    """Returns ['--cookies', path] if config/cookies.txt exists or YT_COOKIES_TXT env var is set."""
    cookies_file = ROOT_DIR / "config" / "cookies.txt"
    if not cookies_file.exists() and os.environ.get("YT_COOKIES_TXT"):
        cookies_file.parent.mkdir(parents=True, exist_ok=True)
        cookies_file.write_text(os.environ["YT_COOKIES_TXT"], encoding="utf-8")
    if cookies_file.exists() and cookies_file.stat().st_size > 100:
        return ["--no-check-certificates", "--cookies", str(cookies_file)]
    return ["--no-check-certificates"]


def scout_youtube_candidates(
    queries: List[str],
    category: str,
    min_views: int = 25000,
    min_dur: float = 18.0,
    max_dur: float = 58.0,
    banned_terms: Optional[List[str]] = None,
    required_terms: Optional[List[str]] = None
) -> List[dict]:
    history = load_history()
    seen = set()
    results = []

    banned = [
        "scenepack", "scene pack", "meme", "bts", "rehearsal",
        "dance practice", "interview", "bloopers", "behind the scenes",
        "concept", "fan-made", "ai generated", "whatsapp status", "lyrics edit", "black screen"
    ]
    if banned_terms:
        banned.extend([b.lower() for b in banned_terms])

    for q in queries:
        cmd = ["yt-dlp", *_get_yt_cookies_args(), "--flat-playlist", "--dump-json", "--no-warnings", f"ytsearch25:{q}"]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=40)
            for line in proc.stdout.splitlines():
                if not line.strip():
                    continue
                try:
                    d = json.loads(line)
                    vid = d.get("id")
                    if not vid or vid in seen or is_clip_used(vid, history):
                        continue
                    dur = float(d.get("duration") or 0)
                    views = int(d.get("view_count") or 0)
                    title = d.get("title") or ""
                    channel = d.get("channel") or d.get("uploader") or ""

                    if not (min_dur <= dur <= max_dur) or views < min_views:
                        continue

                    tl = title.lower()
                    if any(b in tl for b in banned):
                        continue

                    try:
                        from copyright_guardian import detect_blocked_song_in_metadata
                        if category != "song_trends" and detect_blocked_song_in_metadata({"title": title, "description": d.get("description", "")}):
                            continue
                    except Exception:
                        pass

                    if required_terms and not any(r.lower() in tl for r in required_terms):
                        continue

                    if is_creator_recent(channel, category, history):
                        continue

                    seen.add(vid)
                    results.append({
                        "id": vid,
                        "title": title,
                        "duration": dur,
                        "views": views,
                        "creator": channel,
                        "url": f"https://www.youtube.com/watch?v={vid}"
                    })
                except Exception:
                    pass
        except Exception as e:
            logger.warning(f"Error executing scout query '{q}': {e}")

    # Source B: TikTok Public (TikWM) — zero YouTube datacenter IP bot-block on Colab!
    try:
        from clip_harvester import scout_tiktok_videos
        for q in queries[:2]:
            clean_q = q.replace("#shorts", "").strip()
            tt_cands = scout_tiktok_videos(clean_q, count=12) or []
            for tc in tt_cands:
                tid = str(tc.get("id") or "")
                if not tid or tid in seen or is_clip_used(tid, history):
                    continue
                dur = float(tc.get("duration") or 0)
                views = int(tc.get("views") or tc.get("play_count") or 0)
                title = tc.get("title") or ""
                creator = tc.get("creator") or tc.get("author") or "TikTok Editor"
                dl_url = tc.get("play_url") or tc.get("url") or ""
                if not dl_url or not (min_dur <= dur <= max_dur) or views < min_views:
                    continue
                tl = title.lower()
                if any(b in tl for b in banned):
                    continue
                if required_terms and not any(r.lower() in tl for r in required_terms):
                    continue
                if is_creator_recent(creator, category, history):
                    continue
                try:
                    from copyright_guardian import detect_blocked_song_in_metadata
                    if category != "song_trends" and detect_blocked_song_in_metadata({"title": title}):
                        continue
                except Exception:
                    pass
                seen.add(tid)
                results.append({
                    "id": tid,
                    "title": title,
                    "duration": dur,
                    "views": views,
                    "creator": creator,
                    "url": dl_url,
                    "platform": "tiktok"
                })
    except Exception as e:
        logger.warning(f"TikTok scout note: {e}")

    # Sort descending by view count
    results.sort(key=lambda x: x["views"], reverse=True)
    return results


def download_and_verify_clip(vid: str, category: str, url: Optional[str] = None, topic: str = "", title: str = "") -> Optional[dict]:
    cat_dir = INPUT_DIR / category
    cat_dir.mkdir(parents=True, exist_ok=True)
    out_path = cat_dir / f"{vid}.mp4"

    if not out_path.exists() or out_path.stat().st_size < 500_000:
        dl_url = url or f"https://www.youtube.com/watch?v={vid}"
        downloaded = False
        last_err = ""

        # Direct HTTP / social download for TikTok / non-YouTube URLs
        if "youtube.com" not in dl_url and "youtu.be" not in dl_url:
            try:
                import urllib.request
                req = urllib.request.Request(
                    dl_url,
                    headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Referer": "https://www.tikwm.com/"},
                )
                with urllib.request.urlopen(req, timeout=45) as resp, open(out_path, "wb") as f:
                    f.write(resp.read())
                if out_path.exists() and out_path.stat().st_size >= 500_000:
                    downloaded = True
            except Exception as e:
                last_err = f"direct_http: {e}"
            if not downloaded:
                try:
                    proc = subprocess.run(
                        ["yt-dlp", "-o", str(out_path), dl_url],
                        capture_output=True, text=True, timeout=60,
                    )
                    if proc.returncode == 0 and out_path.exists() and out_path.stat().st_size >= 500_000:
                        downloaded = True
                except Exception as e:
                    last_err = f"{last_err} | ytdlp_social: {e}"
            if not downloaded:
                try:
                    from universal_downloader import download_video
                    res_p = download_video(dl_url, out_path)
                    if res_p and pathlib.Path(res_p).exists() and pathlib.Path(res_p).stat().st_size >= 500_000:
                        downloaded = True
                except Exception as e:
                    last_err = f"{last_err} | universal_dl: {e}"

        # YouTube multi-strategy download
        if not downloaded:
            cookies_args = _get_yt_cookies_args()
            strategies = [
                ["yt-dlp", *cookies_args, "-f", "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best", "--merge-output-format", "mp4", "-o", str(out_path), dl_url],
                ["yt-dlp", *cookies_args, "--extractor-args", "youtube:player_client=tv,android_vr,web_embedded", "-f", "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best", "--merge-output-format", "mp4", "-o", str(out_path), dl_url],
            ]
            for cmd in strategies:
                try:
                    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
                    if proc.returncode == 0 and out_path.exists() and out_path.stat().st_size >= 500_000:
                        downloaded = True
                        break
                    err_lines = [l for l in (proc.stderr or "").splitlines() if "ERROR:" in l]
                    if err_lines:
                        last_err = err_lines[-1]
                except Exception as e:
                    last_err = str(e)

        # Fallback to pytubefix (bypasses yt-dlp bot-checks on Colab when PO-token / Android client works)
        if not downloaded and ("youtube.com" in dl_url or "youtu.be" in dl_url):
            try:
                from pytubefix import YouTube
                yt = YouTube(dl_url, client="WEB")
                stream = yt.streams.filter(progressive=True, file_extension="mp4").order_by("resolution").desc().first()
                if stream:
                    stream.download(output_path=str(cat_dir), filename=f"{vid}.mp4")
                    if out_path.exists() and out_path.stat().st_size >= 500_000:
                        downloaded = True
            except Exception as pe:
                last_err = f"{last_err} | pytubefix: {pe}"

        if not downloaded:
            logger.warning(f"Failed to download {vid}: {last_err[:180]}")
            return None

    # Vision QA: Check dimensions, fps, duration, and white pixel density
    try:
        cap = cv2.VideoCapture(str(out_path))
        fps = cap.get(cv2.CAP_PROP_FPS)
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        dur = count / fps if fps > 0 else 0

        if dur < 10.0 or w < 480 or h < 480:
            cap.release()
            return None

        # Sample 5 frame fractions
        white_fractions = []
        for p in [0.2, 0.4, 0.5, 0.6, 0.8]:
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(count * p))
            ret, frame = cap.read()
            if ret:
                # White pixel test
                white = ((frame[:, :, 0] > 215) & (frame[:, :, 1] > 215) & (frame[:, :, 2] > 215)).mean()
                white_fractions.append(float(white))
        cap.release()

        avg_white = sum(white_fractions) / len(white_fractions) if white_fractions else 0.0
        # If average white > 25%, it's almost certainly a meme template or white card
        if avg_white > 0.25:
            logger.warning(f"Rejecting {vid}: High average white fraction ({avg_white:.1%})")
            return None

        clip_info = {
            "id": vid,
            "title": title or vid,
            "local_path": str(out_path),
            "width": w,
            "height": h,
            "fps": fps,
            "duration": dur,
            "avg_white": avg_white
        }

        # Side-by-side Dual-LLM Verification (tests each downloaded clip immediately)
        if topic and os.environ.get("DUAL_MODEL_HARVESTER", "1") in ("1", "true", "True"):
            try:
                import shutil
                from llm_director import curate_and_rank_clips
                checked = curate_and_rank_clips(
                    candidates=[clip_info],
                    topic=topic,
                    target_count=1,
                    use_local_model=bool(shutil.which("ollama")),
                    api_key=os.environ.get("GEMINI_API_KEY"),
                )
                if not checked:
                    logger.warning(f"🧠 [LLM Side-by-Side Reject] {vid} ({title[:40]}) rejected for '{topic}'")
                    return None
                logger.info(f"🧠 [LLM Side-by-Side Pass] {vid} verified for '{topic}'")
            except Exception as le:
                logger.warning(f"LLM side-by-side check note ({vid}): {le}")

        return clip_info
    except Exception as e:
        logger.warning(f"Error during vision QA for {vid}: {e}")
        return None


def generate_proof_sheet(video_path: pathlib.Path, out_proof: pathlib.Path) -> pathlib.Path:
    cap = cv2.VideoCapture(str(video_path))
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    fps = cap.get(cv2.CAP_PROP_FPS)
    cols, rows = 4, 3
    w_thumb, h_thumb = 270, 480
    sheet = Image.new("RGB", (cols * w_thumb, rows * h_thumb))

    indices = [int(total * (i + 0.5) / 12) for i in range(12)]
    for idx, frame_idx in enumerate(indices):
        cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
        ret, frame = cap.read()
        if ret:
            frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            thumb = Image.fromarray(frame_rgb).resize((w_thumb, h_thumb), Image.Resampling.LANCZOS)
            sheet.paste(thumb, ((idx % cols) * w_thumb, (idx // cols) * h_thumb))
    cap.release()
    out_proof.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(str(out_proof), quality=92)
    return out_proof


def generate_viral_metadata(
    topic: str,
    category: str,
    clips: List[dict],
    song: Optional[str] = None
) -> Tuple[str, str, List[str]]:
    """
    Generates high-CTR Title, Description, and 3-tier Hashtags:
      1. Related (topic, franchise, category)
      2. Unrelated / broad viral discovery (#fyp, #viral, #explore, etc.)
      3. Popular & currently trending hashtags (via hashtag_harvester)
    """
    slug = topic.lower().replace(" ", "").replace(":", "").replace("'", "")
    slug_under = topic.lower().replace(" ", "_").replace(":", "").replace("'", "")

    # 1. Related hashtags
    if category == "cinema":
        related_tags = [f"#{slug}", "#movieedits", "#cinemaedits", "#4kedit", "#film", "#scene", "#bestmoments"]
        title = f"Ranking Best {topic} Edits 🔥 (4K) #shorts"
        hook = f"Which {topic} edit gave you chills? Rank 3 to Rank 1!"
    elif category == "tv_series":
        related_tags = [f"#{slug}", "#seriesedits", "#tvedits", "#tvseries", "#4kedit", "#bestscenes"]
        title = f"Ranking Best {topic} Edits 🔥 (Series) #shorts"
        hook = f"Which {topic} edit hit the hardest? Rank 3 to Rank 1!"
    elif category == "mentalist":
        related_tags = ["#thementalist", "#patrickjane", "#simonbaker", "#redjohn", "#mindgames", "#cbi", "#seriesedits"]
        title = "Ranking Best Patrick Jane Edits 🔥 (The Mentalist) #shorts"
        hook = "Which Patrick Jane moment was peak genius? Rank 3 to Rank 1!"
    else:
        s_name = song or topic
        s_slug = s_name.lower().replace(" ", "").replace("'", "")
        related_tags = [f"#{s_slug}", "#phonk", "#phonkedit", "#cinemaedits", "#musicedit", "#4kedit", "#velocity"]
        title = f"Ranking Best '{s_name}' Edits 🔥 (4K) #shorts"
        hook = f"Which '{s_name}' edit gave you the biggest goosebumps? Rank 3 to Rank 1!"

    # 2. Unrelated / broad viral discovery hashtags
    unrelated_tags = ["#fyp", "#foryou", "#viral", "#trending", "#explore", "#youtubeshorts", "#sigma", "#aesthetic", "#reels"]

    # 3. Popular & currently trending hashtags from live harvester
    trending_tags: List[str] = []
    try:
        from hashtag_harvester import harvest_trending_hashtags
        trending_tags = harvest_trending_hashtags()[:8]
    except Exception:
        trending_tags = ["#naofloppa", "#shortsfeed", "#viralshorts", "#edits"]

    # Deduplicate preserving order
    all_hashtags: List[str] = []
    for t in related_tags + unrelated_tags + trending_tags + ["#shorts", "#otakusnapster"]:
        tl = t.lower() if t.startswith("#") else f"#{t.lower()}"
        if tl not in all_hashtags:
            all_hashtags.append(tl)

    credits_lines = "\n".join([f"- Rank {3 - i}: {cl['creator']}" for i, cl in enumerate(clips[::-1])])
    song_line = f"\nSong: {song}" if song else ""
    description = (
        f"{hook}{song_line}\n"
        f"Original Edit Credits:\n{credits_lines}\n\n"
        f"Related: {' '.join(related_tags)}\n"
        f"Trending: {' '.join(trending_tags)}\n"
        f"Discover: {' '.join(unrelated_tags)} #shorts #otakusnapster"
    )
    tags = [h.lstrip("#") for h in all_hashtags[:15]]
    return title[:100], description[:5000], tags


def _load_yt_credentials():
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    scopes = [
        "https://www.googleapis.com/auth/youtube.upload",
        "https://www.googleapis.com/auth/youtube"
    ]
    tok_path = ROOT_DIR / "config" / "youtube_token.json"
    if not tok_path.exists() and os.environ.get("YT_TOKEN_JSON"):
        tok_path.parent.mkdir(parents=True, exist_ok=True)
        tok_path.write_text(os.environ["YT_TOKEN_JSON"], encoding="utf-8")
    if not tok_path.exists():
        raise FileNotFoundError("Missing config/youtube_token.json (or YT_TOKEN_JSON env var)")
    creds = Credentials.from_authorized_user_file(str(tok_path), scopes)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        tok_path.write_text(creds.to_json(), encoding="utf-8")
    return creds


def upload_short_to_youtube(meta_path: pathlib.Path) -> Optional[str]:
    """Uploads and schedules a rendered Short directly to YouTube using config/youtube_token.json."""
    try:
        from googleapiclient.discovery import build
        from googleapiclient.http import MediaFileUpload
        with open(meta_path, "r", encoding="utf-8") as f:
            meta = json.load(f)
        if meta.get("youtube_video_id"):
            return meta.get("youtube_url")
        creds = _load_yt_credentials()
        youtube = build("youtube", "v3", credentials=creds)
        body = {
            "snippet": {
                "title": meta["title"][:100],
                "description": meta["description"][:5000],
                "tags": meta.get("tags", [])[:15],
                "categoryId": str(meta.get("category_id", "1")),
            },
            "status": {
                "privacyStatus": "private",
                "publishAt": meta["scheduled_time"],
                "selfDeclaredMadeForKids": False,
            },
        }
        media = MediaFileUpload(meta["video_path"], chunksize=4 * 1024 * 1024, resumable=True, mimetype="video/mp4")
        req = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
        resp = None
        while resp is None:
            _, resp = req.next_chunk()
        vid = resp["id"]
        url = f"https://youtube.com/shorts/{vid}"
        meta["youtube_video_id"] = vid
        meta["youtube_url"] = url
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(meta, f, indent=2)
        logger.info(f"🚀 UPLOADED & SCHEDULED: {url} -> {meta['scheduled_time']}")
        return url
    except Exception as e:
        logger.warning(f"YouTube upload skipped/failed for {meta_path.name}: {e}")
        return None


def check_blocked_channel_videos(max_videos: int = 200) -> dict:
    """Scans the YouTube channel for globally blocked, rejected, or region-restricted videos."""
    try:
        from googleapiclient.discovery import build
        creds = _load_yt_credentials()
        yt = build("youtube", "v3", credentials=creds)
        ch = yt.channels().list(mine=True, part="contentDetails,snippet").execute()
        uploads_id = ch["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
        vids = []
        next_page = None
        while len(vids) < max_videos:
            pl = yt.playlistItems().list(
                playlistId=uploads_id, part="contentDetails", maxResults=50, pageToken=next_page
            ).execute()
            vids.extend([i["contentDetails"]["videoId"] for i in pl.get("items", [])])
            next_page = pl.get("nextPageToken")
            if not next_page:
                break

        global_blocks = []
        partial_blocks = []
        for i in range(0, len(vids), 50):
            resp = yt.videos().list(id=",".join(vids[i:i + 50]), part="snippet,status,contentDetails").execute()
            for v in resp.get("items", []):
                st = v.get("status", {})
                cd = v.get("contentDetails", {})
                sn = v.get("snippet", {})
                up_st = st.get("uploadStatus", "")
                rej = st.get("rejectionReason", "")
                blocked_regions = cd.get("regionRestriction", {}).get("blocked", [])
                vid_id = v["id"]
                if up_st in ("rejected", "failed") or rej or blocked_regions:
                    entry = {
                        "id": vid_id,
                        "title": sn.get("title"),
                        "uploadStatus": up_st,
                        "rejectionReason": rej,
                        "privacyStatus": st.get("privacyStatus"),
                        "blockedRegionsCount": len(blocked_regions),
                        "url": f"https://youtube.com/shorts/{vid_id}",
                    }
                    if len(blocked_regions) >= 100 or up_st in ("rejected", "failed") or rej:
                        global_blocks.append(entry)
                    else:
                        partial_blocks.append(entry)
        return {"scanned": len(vids), "global_blocks": global_blocks, "partial_blocks": partial_blocks}
    except Exception as e:
        logger.warning(f"Channel block scan skipped: {e}")
        return {"scanned": 0, "global_blocks": [], "partial_blocks": [], "error": str(e)}


def apply_dual_engine_copyright_shield(
    video_path: pathlib.Path,
    source_clips: List[dict],
    topic: str = "",
    genre: str = "action_thriller"
) -> pathlib.Path:
    """
    Dual-Engine Copyright Filter & Auto-Tweaker:
      - Engine 1 (Metadata & YouTube Content-ID Scan): inspects source clips & final MP4 via copyright_guardian.
      - Engine 2 (Transformative Audio/Visual Shield): if any copyright asset/CID risk is detected, applies
        +5% pitch/tempo shift, 0.94x zoom/crop, color grade shift, or replaces claimed audio with clean BGM.
    """
    if os.environ.get("DUAL_ENGINE_COPYRIGHT_SHIELD", "1") not in ("1", "true", "True"):
        return video_path
    try:
        from copyright_guardian import scan_final_video_copyright, apply_minor_copyright_tweaks
        norm_clips = [{"id": f"yt_{c['id']}" if not str(c.get("id", "")).startswith("yt_") else c["id"], **c} for c in source_clips]
        audit = scan_final_video_copyright(video_path, norm_clips)
        if not audit.get("clean", True):
            risk = audit.get("risk_level", "medium")
            logger.warning(f"🛡️ [Dual-Engine Copyright Filter] Risk={risk.upper()} | Reasons={audit.get('reasons')}")
            video_path = apply_minor_copyright_tweaks(
                video_path,
                topic=topic,
                genre=genre,
                replace_audio_with_bgm=(risk == "high"),
            )
            logger.info(f"🛡️ [Dual-Engine Copyright Shield] Transformative tweaks applied -> {video_path.name}")
        else:
            logger.info("🛡️ [Dual-Engine Copyright Filter] Clean — 0 copyright/Content-ID flags.")
    except Exception as e:
        logger.warning(f"Dual-engine copyright shield note: {e}")
    return video_path


def book_schedule_and_metadata(
    category: str,
    video_path: pathlib.Path,
    title: str,
    description: str,
    tags: List[str],
    auto_upload: bool = False
) -> dict:
    import queue_manager
    slot_utc, slot_human = queue_manager.get_next_available_slot_utc()
    meta = {
        "video_path": str(video_path),
        "title": title,
        "description": description,
        "tags": tags,
        "category_id": "1",
        "scheduled_time": slot_utc,
        "scheduled_human": slot_human,
        "category": category
    }
    meta_path = OUTPUT_DIR / f"{video_path.stem}_metadata.json"
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2)
    logger.info(f"Booked schedule slot {slot_utc} ({slot_human}) -> {meta_path.name}")
    if auto_upload:
        upload_short_to_youtube(meta_path)
    return meta


def _dual_llm_select_candidates(topic: str, candidates: List[dict], need: int = 5) -> List[dict]:
    """
    LLM-First Pre-Download Selector:
      Sends harvested candidate metadata (title, creator, views, duration, platform) to the Dual LLM
      (Ollama qwen2.5vl:7b / minicpm-v:8b or Gemini) BEFORE downloading any video, so only relevant
      clips are downloaded (zero mindless downloading).
    """
    if not candidates or os.environ.get("DUAL_MODEL_HARVESTER", "1") not in ("1", "true", "True"):
        return candidates[:need]

    pool = candidates[:20]
    prompt_lines = [
        f"You are an elite YouTube Shorts video curator for topic: '{topic}'.",
        f"Pick the best {need} authentic fan edits from the list below that strictly match '{topic}'.",
        "Reject tutorials, CapCut templates, car edits, gameplay, interviews, memes, or unrelated shows.",
        "Return ONLY a JSON array of selected 0-based indices, e.g. [0, 2, 4, 5, 7].",
        "",
    ]
    for idx, c in enumerate(pool):
        prompt_lines.append(
            f"[{idx}] {c.get('title', '')[:80]} | creator={c.get('creator', '')} | views={c.get('views', 0)} | dur={c.get('duration', 0)}s | src={c.get('platform', 'yt')}"
        )
    prompt = "\n".join(prompt_lines)

    import re, shutil, urllib.request
    selected_indices: List[int] = []

    # 1. Try Gemini API if available
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if api_key:
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={api_key}"
            body = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8")
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            txt = data["candidates"][0]["content"]["parts"][0]["text"]
            m = re.search(r"\[[\d,\s]+\]", txt)
            if m:
                selected_indices = [int(i) for i in json.loads(m.group(0)) if 0 <= int(i) < len(pool)]
        except Exception as e:
            logger.debug(f"Gemini pre-select note: {e}")

    # 2. Try local Ollama (qwen2.5vl:7b / minicpm-v:8b) if Gemini didn't select
    if not selected_indices and shutil.which("ollama"):
        for model_name in ("qwen2.5vl:7b", "minicpm-v:8b", "qwen2.5vl:3b"):
            try:
                body = json.dumps({"model": model_name, "prompt": prompt, "stream": False}).encode("utf-8")
                req = urllib.request.Request("http://127.0.0.1:11434/api/generate", data=body, headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=30) as resp:
                    txt = json.loads(resp.read().decode("utf-8", errors="replace")).get("response", "")
                m = re.search(r"\[[\d,\s]+\]", txt)
                if m:
                    selected_indices = [int(i) for i in json.loads(m.group(0)) if 0 <= int(i) < len(pool)]
                    if selected_indices:
                        logger.info(f"🧠 [Dual-LLM Pre-Select ({model_name})] Picked indices {selected_indices} for '{topic}' before downloading!")
                        break
            except Exception:
                continue

    if selected_indices:
        chosen = [pool[i] for i in selected_indices]
        # Append remaining pool items only as silent fallback if chosen downloads fail
        rest = [c for idx, c in enumerate(pool) if idx not in selected_indices]
        return chosen + rest[:3]
    return candidates


def _dual_model_curate(topic: str, verified_clips: List[dict], need: int = 3) -> List[dict]:
    """
    Dual-Model Harvester Gate:
      Passes candidate clips through llm_director.curate_and_rank_clips()
      (VLM #1 qwen2.5vl + VLM #2 minicpm-v / Gemini Brain) to filter off-topic edits
      and rank by visual quality + views. Falls back gracefully if no VLM is active.
    """
    if os.environ.get("DUAL_MODEL_HARVESTER", "1") not in ("1", "true", "True") or len(verified_clips) <= need:
        return verified_clips[:need]
    try:
        import shutil
        from llm_director import curate_and_rank_clips
        curated = curate_and_rank_clips(
            candidates=verified_clips,
            topic=topic,
            target_count=need,
            use_local_model=bool(shutil.which("ollama")),
            api_key=os.environ.get("GEMINI_API_KEY"),
        )
        if curated and len(curated) >= need:
            logger.info(f"🧠 [Dual-Model Harvester] Selected {len(curated)}/{len(verified_clips)} verified clips for '{topic}'")
            return curated[:need]
    except Exception as e:
        logger.warning(f"Dual-model harvester fallback ({e}); using OpenCV + view-ranked clips.")
    return verified_clips[:need]


def _pick_fresh_topics(category: str, fallbacks: List[str]) -> List[str]:
    """Dynamically discovers ordered fresh trending topics/songs not yet rendered in output/ or used_titles."""
    history = load_history()
    used_titles = {t.lower() for t in history.get("used_titles", [])}
    existing_stems = {p.stem.lower() for p in OUTPUT_DIR.glob("*_master_short.mp4")} | {
        p.stem.lower() for p in OUTPUT_DIR.glob("*_auto_short.mp4")
    }

    def _is_used(cand: str) -> bool:
        cl = cand.strip().lower()
        slug = cl.replace(" ", "_").replace(":", "")
        return cl in used_titles or any(slug in s for s in existing_stems)

    candidates: List[str] = []
    try:
        if category == "song_trends":
            from song_trend_radar import scan_dynamic_song_virality
            rep = scan_dynamic_song_virality() or {}
            for item in rep.get("ranked_songs", []):
                s = item.get("song") or item.get("name")
                if s:
                    candidates.append(s)
        elif category == "tv_series":
            generic_noise = {"lines", "like", "generated", "hexed", "shorts", "edit", "edits", "series", "movie"}
            try:
                from tv_series_radar import scan_dynamic_tv_virality
                rep = scan_dynamic_tv_virality() or {}
                for item in rep.get("ranked_shows", []):
                    t = (item.get("show") or item.get("topic") or item.get("title") or "").strip()
                    if t and t.lower() not in generic_noise and len(t) >= 4:
                        candidates.append(t)
            except Exception:
                pass
            cat_file = ROOT_DIR / "niche_catalog.json"
            if cat_file.exists():
                with open(cat_file, "r", encoding="utf-8") as f:
                    cat_data = json.load(f)
                for item in cat_data.get("live_3day_top_topics", []):
                    sub = (item.get("subcategory") or "").lower()
                    srcs = " ".join(item.get("sources") or []).lower()
                    if "television" in srcs or "tv" in sub or "series" in sub or "drama" in (item.get("genre") or "").lower():
                        t = (item.get("topic") or "").strip()
                        if t and t.lower() not in generic_noise and len(t) >= 4:
                            candidates.append(t)
        else:
            generic_cinema_noise = {"hexed", "generated", "like", "lines", "shorts", "edit", "edits", "movie", "cinema", "trending"}
            try:
                from llm_virality_brain import execute_virality_brain_scan
                brain_rep = execute_virality_brain_scan() or {}
                for item in brain_rep.get("ranked_topics", brain_rep.get("top_topics", [])):
                    t = (item.get("topic") or item.get("title") or "").strip()
                    if t and t.lower() not in generic_cinema_noise and len(t) >= 4:
                        candidates.append(t)
            except Exception:
                pass
            try:
                from virality_radar import scan_virality
                rep = scan_virality() or {}
                for item in rep.get("top_topics", []):
                    t = (item.get("topic") or "").strip()
                    if t and t.lower() not in generic_cinema_noise and len(t) >= 4:
                        candidates.append(t)
            except Exception:
                pass
            cat_file = ROOT_DIR / "niche_catalog.json"
            if cat_file.exists():
                with open(cat_file, "r", encoding="utf-8") as f:
                    cat_data = json.load(f)
                for item in cat_data.get("live_3day_top_topics", []):
                    t = (item.get("topic") or "").strip()
                    if t and t.lower() not in generic_cinema_noise and len(t) >= 4:
                        candidates.append(t)
    except Exception as e:
        logger.warning(f"Dynamic topic discovery note for {category}: {e}")

    ordered: List[str] = []
    seen = set()
    for cand in candidates + fallbacks:
        cl = cand.strip().lower()
        if cl and cl not in seen and not _is_used(cand):
            seen.add(cl)
            ordered.append(cand)
    return ordered or fallbacks


def produce_cinema_short(movie_title: Optional[str] = None, clip_dur: float = 0.0, full_uncut: bool = True, auto_upload: bool = False) -> Optional[pathlib.Path]:
    logger.info("🎬 === PRODUCING CATEGORY 1: CINEMA SHORT (FULL UNCUT) ===")
    history = load_history()
    topic_pool = [movie_title] if movie_title else _pick_fresh_topics(
        "cinema", ["The Dark Knight", "Fight Club", "Interstellar", "Oppenheimer", "Blade Runner 2049"]
    )
    topic = topic_pool[0]
    verified_clips = []
    for cand_topic in topic_pool[:4]:
        queries = [
            f"{cand_topic} 4k edit #shorts",
            f"{cand_topic} badass edit #shorts",
            f"{cand_topic} sigma edit #shorts"
        ]
        candidates = scout_youtube_candidates(queries, category="cinema", min_views=30000)
        logger.info(f"Found {len(candidates)} candidate cinema edits for '{cand_topic}'")
        candidates = _dual_llm_select_candidates(cand_topic, candidates, need=5)
        verified_clips = []
        for c in candidates:
            if len(verified_clips) >= 5:
                break
            vinfo = download_and_verify_clip(c["id"], "cinema", url=c.get("url"), topic=cand_topic, title=c.get("title", ""))
            if vinfo:
                vinfo["views"] = c["views"]
                vinfo["creator"] = c["creator"]
                vinfo["id"] = c["id"]
                vinfo["title"] = c["title"]
                verified_clips.append(vinfo)
                logger.info(f"  ✅ Verified #{len(verified_clips)}: {c['creator']} - {c['title']} ({c['views']:,} views)")
        if len(verified_clips) >= 3:
            topic = cand_topic
            break

    if len(verified_clips) < 3:
        logger.error(f"Insufficient verified clips for cinema ({len(verified_clips)}/3)")
        return None

    verified_clips = _dual_model_curate(topic, verified_clips, need=3)
    # Sort descending by views so Rank 1 (highest views) is index 0
    verified_clips.sort(key=lambda x: x["views"], reverse=True)
    labels = ["CLIMAX 4K", "VIRAL EDIT", "TOP TIER"]
    for i, cl in enumerate(verified_clips):
        cl["short_label"] = labels[i] if i < len(labels) else f"EDIT #{i+1}"

    slug = topic.lower().replace(" ", "_").replace(":", "")
    out_mp4 = OUTPUT_DIR / f"cinema_{slug}_master_short.mp4"

    from dsp_renderer import render_edit_ranking
    res = render_edit_ranking(
        topic=topic,
        clips=verified_clips,
        output_mp4=out_mp4,
        clip_dur=0.0 if full_uncut else float(clip_dur),
        genre="action_thriller",
        full_uncut=full_uncut
    )
    res = apply_dual_engine_copyright_shield(res, verified_clips, topic=topic, genre="action_thriller")

    proof = generate_proof_sheet(res, OUTPUT_DIR / f"{res.stem}_proof.jpg")
    logger.info(f"Generated proof sheet: {proof.name}")

    # Update history
    for cl in verified_clips:
        nid = f"yt_{cl['id']}"
        if nid not in history["used_clip_ids"]:
            history["used_clip_ids"].append(nid)
    history["recent_creators_by_cat"].setdefault("cinema", [])
    for cl in verified_clips:
        cr = cl["creator"]
        if cr not in history["recent_creators_by_cat"]["cinema"]:
            history["recent_creators_by_cat"]["cinema"].append(cr)
    save_history(history)

    title, desc, tags = generate_viral_metadata(topic, "cinema", verified_clips)
    book_schedule_and_metadata(
        category="cinema",
        video_path=res,
        title=title,
        description=desc,
        tags=tags,
        auto_upload=auto_upload
    )
    return res


def produce_tv_series_short(series_title: Optional[str] = None, clip_dur: float = 0.0, full_uncut: bool = True, auto_upload: bool = False) -> Optional[pathlib.Path]:
    logger.info("📺 === PRODUCING CATEGORY 2: TV SERIES SHORT (FULL UNCUT) ===")
    history = load_history()
    topic_pool = [series_title] if series_title else _pick_fresh_topics(
        "tv_series", ["Breaking Bad", "Better Call Saul", "Peaky Blinders", "The Boys", "Dexter"]
    )
    topic = topic_pool[0]
    verified_clips = []
    for cand_topic in topic_pool[:4]:
        queries = [
            f"{cand_topic} 4k edit #shorts",
            f"{cand_topic} badass edit #shorts",
            f"{cand_topic} sigma edit #shorts"
        ]
        candidates = scout_youtube_candidates(
            queries,
            category="tv_series",
            min_views=30000,
            banned_terms=["amv", "anime", "car edit", "bmw", "football", "cricket"]
        )
        logger.info(f"Found {len(candidates)} candidate TV edits for '{cand_topic}'")

        candidates = _dual_llm_select_candidates(cand_topic, candidates, need=5)
        verified_clips = []
        for c in candidates:
            if len(verified_clips) >= 5:
                break
            vinfo = download_and_verify_clip(c["id"], "tv_series", url=c.get("url"), topic=cand_topic, title=c.get("title", ""))
            if vinfo:
                vinfo["views"] = c["views"]
                vinfo["creator"] = c["creator"]
                vinfo["id"] = c["id"]
                vinfo["title"] = c["title"]
                verified_clips.append(vinfo)
                logger.info(f"  ✅ Verified #{len(verified_clips)}: {c['creator']} - {c['title']} ({c['views']:,} views)")
        if len(verified_clips) >= 3:
            topic = cand_topic
            break

    if len(verified_clips) < 3:
        logger.error(f"Insufficient verified clips for TV series ({len(verified_clips)}/3)")
        return None

    verified_clips = _dual_model_curate(topic, verified_clips, need=3)
    verified_clips.sort(key=lambda x: x["views"], reverse=True)
    labels = ["BADASS PEAK", "METAMORPHOSIS", "COLD MOMENT"]
    for i, cl in enumerate(verified_clips):
        cl["short_label"] = labels[i] if i < len(labels) else f"EDIT #{i+1}"

    slug = topic.lower().replace(" ", "_").replace(":", "")
    out_mp4 = OUTPUT_DIR / f"tv_{slug}_master_short.mp4"

    from dsp_renderer import render_edit_ranking
    res = render_edit_ranking(
        topic=topic,
        clips=verified_clips,
        output_mp4=out_mp4,
        clip_dur=0.0 if full_uncut else float(clip_dur),
        genre="crime_drama",
        full_uncut=full_uncut
    )
    res = apply_dual_engine_copyright_shield(res, verified_clips, topic=topic, genre="crime_drama")

    proof = generate_proof_sheet(res, OUTPUT_DIR / f"{res.stem}_proof.jpg")
    logger.info(f"Generated proof sheet: {proof.name}")

    for cl in verified_clips:
        nid = f"yt_{cl['id']}"
        if nid not in history["used_clip_ids"]:
            history["used_clip_ids"].append(nid)
    history["recent_creators_by_cat"].setdefault("tv_series", [])
    for cl in verified_clips:
        cr = cl["creator"]
        if cr not in history["recent_creators_by_cat"]["tv_series"]:
            history["recent_creators_by_cat"]["tv_series"].append(cr)
    save_history(history)

    title, desc, tags = generate_viral_metadata(topic, "tv_series", verified_clips)
    book_schedule_and_metadata(
        category="tv_series",
        video_path=res,
        title=title,
        description=desc,
        tags=tags,
        auto_upload=auto_upload
    )
    return res


def produce_mentalist_short(clip_dur: float = 0.0, full_uncut: bool = True, auto_upload: bool = False) -> Optional[pathlib.Path]:
    logger.info("☕ === PRODUCING CATEGORY 3: THE MENTALIST SHORT (FULL UNCUT) ===")
    history = load_history()
    topic = "The Mentalist"
    queries = [
        "Patrick Jane edit #shorts",
        "The Mentalist edit #shorts",
        "Patrick Jane Red John edit #shorts",
        "Simon Baker Patrick Jane edit #shorts",
        "Patrick Jane sigma edit #shorts",
        "The Mentalist Patrick Jane badass edit",
        "Patrick Jane smart moments #shorts",
        "The Mentalist Patrick Jane scenes #shorts"
    ]
    candidates = scout_youtube_candidates(
        queries,
        category="mentalist",
        min_views=500,
        banned_terms=["cynex", "yuki", "vertix", "dance", "gangnam", "funny", "reaction"],
        required_terms=["patrick", "jane", "mentalist", "red john"]
    )
    logger.info(f"Found {len(candidates)} candidate Mentalist edits")
    candidates = _dual_llm_select_candidates(topic, candidates, need=5)

    verified_clips = []
    for c in candidates:
        if len(verified_clips) >= 3:
            break
        vinfo = download_and_verify_clip(c["id"], "mentalist", url=c.get("url"), topic=topic, title=c.get("title", ""))
        if vinfo:
            vinfo["views"] = c["views"]
            vinfo["creator"] = c["creator"]
            vinfo["id"] = c["id"]
            vinfo["title"] = c["title"]
            verified_clips.append(vinfo)
            logger.info(f"  ✅ Verified #{len(verified_clips)}: {c['creator']} - {c['title']} ({c['views']:,} views)")

    if len(verified_clips) < 3:
        logger.error(f"Insufficient verified clips for Mentalist ({len(verified_clips)}/3)")
        return None

    verified_clips = _dual_model_curate(topic, verified_clips, need=3)
    verified_clips.sort(key=lambda x: x["views"], reverse=True)
    labels = ["EARLY MINDGAME", "HES SMARTER", "LAST JANE"]
    for i, cl in enumerate(verified_clips):
        cl["short_label"] = labels[i] if i < len(labels) else f"EDIT #{i+1}"

    out_mp4 = OUTPUT_DIR / "mentalist_patrick_jane_auto_short.mp4"

    from dsp_renderer import render_edit_ranking
    res = render_edit_ranking(
        topic=topic,
        clips=verified_clips,
        output_mp4=out_mp4,
        clip_dur=0.0 if full_uncut else float(clip_dur),
        genre="mystery_detective",
        full_uncut=full_uncut
    )
    res = apply_dual_engine_copyright_shield(res, verified_clips, topic=topic, genre="mystery_detective")

    proof = generate_proof_sheet(res, OUTPUT_DIR / f"{res.stem}_proof.jpg")
    logger.info(f"Generated proof sheet: {proof.name}")

    for cl in verified_clips:
        nid = f"yt_{cl['id']}"
        if nid not in history["used_clip_ids"]:
            history["used_clip_ids"].append(nid)
    history["recent_creators_by_cat"].setdefault("mentalist", [])
    for cl in verified_clips:
        cr = cl["creator"]
        if cr not in history["recent_creators_by_cat"]["mentalist"]:
            history["recent_creators_by_cat"]["mentalist"].append(cr)
    save_history(history)

    title, desc, tags = generate_viral_metadata(topic, "mentalist", verified_clips)
    book_schedule_and_metadata(
        category="mentalist",
        video_path=res,
        title=title,
        description=desc,
        tags=tags,
        auto_upload=auto_upload
    )
    return res


def produce_song_trend_short(song_title: Optional[str] = None, clip_dur: float = 0.0, full_uncut: bool = True, auto_upload: bool = False) -> Optional[pathlib.Path]:
    logger.info("🎵 === PRODUCING CATEGORY 4: SONG TREND SHORT (FULL UNCUT) ===")
    history = load_history()
    song_pool = [song_title] if song_title else _pick_fresh_topics(
        "song_trends", ["Memory Reboot", "After Dark", "Metamorphosis", "Resonance"]
    )
    song = song_pool[0]
    verified_clips = []
    for cand_song in song_pool[:4]:
        queries = [
            f"{cand_song} edit 4k #shorts",
            f"{cand_song} cinema edit #shorts"
        ]
        candidates = scout_youtube_candidates(queries, category="song_trends", min_views=40000)
        logger.info(f"Found {len(candidates)} candidate song edits for '{cand_song}'")

        candidates = _dual_llm_select_candidates(cand_song, candidates, need=5)
        verified_clips = []
        for c in candidates:
            if len(verified_clips) >= 5:
                break
            vinfo = download_and_verify_clip(c["id"], "song_trends", url=c.get("url"), topic=cand_song, title=c.get("title", ""))
            if vinfo:
                vinfo["views"] = c["views"]
                vinfo["creator"] = c["creator"]
                vinfo["id"] = c["id"]
                vinfo["title"] = c["title"]
                verified_clips.append(vinfo)
                logger.info(f"  ✅ Verified #{len(verified_clips)}: {c['creator']} - {c['title']} ({c['views']:,} views)")
        if len(verified_clips) >= 3:
            song = cand_song
            break

    if len(verified_clips) < 3:
        logger.error(f"Insufficient verified clips for song trends ({len(verified_clips)}/3)")
        return None

    verified_clips = _dual_model_curate(song, verified_clips, need=3)
    verified_clips.sort(key=lambda x: x["views"], reverse=True)
    slug = song.lower().replace(" ", "_")
    out_mp4 = OUTPUT_DIR / f"song_{slug}_auto_short.mp4"

    from song_ranking_renderer import render_song_edit_ranking
    res = render_song_edit_ranking(
        banner_title=f"RANKING THE BEST {song.upper()} EDITS",
        clips=verified_clips,
        output_mp4=out_mp4,
        clip_dur=0.0 if full_uncut else float(clip_dur)
    )
    res = apply_dual_engine_copyright_shield(res, verified_clips, topic=song, genre="phonk_trend")

    proof = generate_proof_sheet(res, OUTPUT_DIR / f"{res.stem}_proof.jpg")
    logger.info(f"Generated proof sheet: {proof.name}")

    for cl in verified_clips:
        nid = f"yt_{cl['id']}"
        if nid not in history["used_clip_ids"]:
            history["used_clip_ids"].append(nid)
    history["recent_creators_by_cat"].setdefault("song_trends", [])
    for cl in verified_clips:
        cr = cl["creator"]
        if cr not in history["recent_creators_by_cat"]["song_trends"]:
            history["recent_creators_by_cat"]["song_trends"].append(cr)
    save_history(history)

    title, desc, tags = generate_viral_metadata(song, "song_trends", verified_clips, song=song)
    book_schedule_and_metadata(
        category="song_trends",
        video_path=res,
        title=title,
        description=desc,
        tags=tags,
        auto_upload=auto_upload
    )
    return res


def produce_all_daily_shorts(clip_dur: float = 0.0, full_uncut: bool = True, auto_upload: bool = False) -> dict:
    logger.info("🚀 STARTING ALL-4-CATEGORY DAILY BATCH PRODUCTION (FULL UNCUT)")
    results = {}
    results["cinema"] = str(produce_cinema_short(clip_dur=clip_dur, full_uncut=full_uncut, auto_upload=auto_upload))
    results["tv_series"] = str(produce_tv_series_short(clip_dur=clip_dur, full_uncut=full_uncut, auto_upload=auto_upload))
    results["mentalist"] = str(produce_mentalist_short(clip_dur=clip_dur, full_uncut=full_uncut, auto_upload=auto_upload))
    results["song_trends"] = str(produce_song_trend_short(clip_dur=clip_dur, full_uncut=full_uncut, auto_upload=auto_upload))
    logger.info("✨ COMPLETED DAILY BATCH PRODUCTION:")
    for cat, p in results.items():
        logger.info(f"  {cat}: {p}")
    return results


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--category", choices=["all", "cinema", "tv_series", "mentalist", "song_trends"], default="all")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if args.category == "all":
        produce_all_daily_shorts()
    elif args.category == "cinema":
        produce_cinema_short()
    elif args.category == "tv_series":
        produce_tv_series_short()
    elif args.category == "mentalist":
        produce_mentalist_short()
    elif args.category == "song_trends":
        produce_song_trend_short()
