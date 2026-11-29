"""Multi-platform clip & meme harvester (YouTube, Reddit, TikTok, IG/FB) with Anti-CID pre-filter."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
INPUT_DIR = ROOT / "input"
STATE_DIR = ROOT / "state"
HISTORY_PATH = STATE_DIR / "used_history.json"

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

BLOCKED_CHANNEL_TERMS = (
    "vevo", "official audio", "topic", "records", "music video", "t-series", "sony music",
    "screen culture", "kh studio", "teaserspro", "royal trailer", "dar trailer", "ai studio",
    "patrick.jane3510", "moviealgo",
)
BANNED_TITLE_TERMS = (
    "full movie", "full episode", "official audio", "music video", "lyric video",
    "reaction", "live stream", "interview", "press conference", "happy diwali", "greeting",
    "concept", "fan made", "fan-made", "fanmade", "fan trailer", "unofficial",
    "ai trailer", "ai generated", "ai video", "made with ai", "parody", "spoof", "unreal engine",
    "kissing scene", "hot scene", "hot kissing", "sexy", "18+", "nude", "bold scene", "scenepack",
    "amv", "anime", "cyberpunk", "edgerunners", "demon slayer", "kimetsu", "jujutsu", "naruto",
    "one piece", "bleach", "attack on titan", "solo leveling", "chainsaw man", "dragon ball",
    "my hero academia", "roblox", "free fire", "pubg", "minecraft", "fortnite", "valorant", "gta",
    "tutorial", "how to", "editing pack", "capcut template", "download link", "battle", "prize",
    "worst ai", "editor award", "behind the scenes", "behind the scene", "making of", "vlog",
    "bts", "dance practice", "tari tango", "rehearsal", "bloopers", "blooper", "table read",
    "press junket", "cast reacts", "cast playing", "funny moments", "meme", "pov:", "pov ", "replying to",
    "gl2", "gacha", "gmv", "animation", "dance trend", "grwm", "eating", "storytime", "explained", "outfit check",
)
FAKE_AI_DESC_TERMS = (
    "concept trailer", "fan-made", "fan made", "fanmade", "not an official", "unofficial trailer",
    "ai-generated", "ai generated", "made with ai", "created with ai", "generated using ai",
    "kling ai", "sora ai", "runway gen", "midjourney", "veo 2", "veo 3", "hailuo", "parody trailer",
)

MEME_SUBREDDITS = ("movies", "marvelmemes", "MovieDetails", "television", "bollywoodmemes", "PrequelMemes")


def _history_file() -> Path:
    import os
    custom = os.environ.get("CLIP_HISTORY_PATH", "").strip()
    return Path(custom) if custom else HISTORY_PATH


def _load_history() -> set[str]:
    merged: set[str] = set()
    history_sources = {_history_file(), HISTORY_PATH, ROOT / "patrick_jane_series.json"}
    # Also load from any rendered video metadata in output/
    output_dir = ROOT / "output"
    if output_dir.exists():
        for mf in output_dir.glob("*_metadata.json"):
            history_sources.add(mf)

    for hp in history_sources:
        if hp.exists():
            try:
                data = json.loads(hp.read_text(encoding="utf-8"))
                raw_ids = []
                if isinstance(data, dict):
                    raw_ids.extend(data.get("used_clip_ids", []))
                    # Also extract from original creator credit links in description
                    desc = data.get("description", "")
                    for v_match in re.findall(r"v=([A-Za-z0-9_-]{11})", desc):
                        raw_ids.append(v_match)
                    for ig_match in re.findall(r"/(?:reel|p)/([A-Za-z0-9_-]+)", desc):
                        raw_ids.append(ig_match)
                    for tt_match in re.findall(r"/video/([0-9]+)", desc):
                        raw_ids.append(tt_match)
                elif isinstance(data, list):
                    raw_ids.extend(data)

                for item in raw_ids:
                    s = str(item).strip()
                    if not s:
                        continue
                    merged.add(s)
                    # Normalize prefixes so checking with or without prefix always matches
                    if s.startswith("yt_"):
                        merged.add(s[3:])
                    else:
                        merged.add(f"yt_{s}")
                    if s.startswith("tt_"):
                        merged.add(s[3:])
                    else:
                        merged.add(f"tt_{s}")
                    if s.startswith("ig_"):
                        merged.add(s[3:])
                    else:
                        merged.add(f"ig_{s}")
            except Exception:
                pass
    return merged


def _save_history(ids: set[str]):
    hp = _history_file()
    hp.parent.mkdir(parents=True, exist_ok=True)
    if hp.exists():
        try:
            cur = json.loads(hp.read_text(encoding="utf-8"))
            if isinstance(cur, dict) and "used_clip_ids" in cur:
                cur["used_clip_ids"] = sorted(ids)
                hp.write_text(json.dumps(cur, indent=2, ensure_ascii=False), encoding="utf-8")
                return
        except Exception:
            pass
    hp.write_text(json.dumps(sorted(ids)[-500:], indent=2), encoding="utf-8")


def _load_full_history_data() -> dict:
    hp = _history_file()
    if hp.exists():
        try:
            data = json.loads(hp.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
            return {"used_clip_ids": list(data)}
        except Exception:
            pass
    return {"used_clip_ids": [], "used_titles": [], "recent_creators_by_cat": {}}


def _norm_title_sig(title: str) -> str:
    return " ".join(sorted(set(re.findall(r"[a-z0-9]{3,}", (title or "").lower())) - {"the", "edit", "edits", "shorts", "4k", "hd", "official", "instagram", "tiktok"}))


def is_clip_recently_used(candidate: dict, category_key: str = "general") -> bool:
    """Prevents repeating clips across videos of the same category by checking ID, URL hash,
    normalized title similarity (>=55%), and recent creator repeats."""
    cid = str(candidate.get("id") or "").strip()
    used_ids = _load_history()
    if cid and (cid in used_ids or f"yt_{cid}" in used_ids or cid.removeprefix("yt_") in used_ids):
        return True

    url = str(candidate.get("url") or "").strip()
    if url:
        uh = f"url_{hashlib.md5(url.encode('utf-8')).hexdigest()[:10]}"
        if uh in used_ids:
            return True
        # Check URL video ID directly
        v_ids = re.findall(r"v=([A-Za-z0-9_-]{11})", url) + re.findall(r"/(?:reel|p)/([A-Za-z0-9_-]+)", url) + re.findall(r"/video/([0-9]+)", url)
        for vid in v_ids:
            if vid in used_ids or f"yt_{vid}" in used_ids:
                return True

    data = _load_full_history_data()
    title = str(candidate.get("title") or "")
    t_tokens = set(_norm_title_sig(title).split())
    if len(t_tokens) >= 2:
        for prev_sig in (data.get("used_titles") or [])[-150:]:
            p_tokens = set(prev_sig.split())
            if p_tokens and len(t_tokens & p_tokens) / max(len(t_tokens), len(p_tokens)) >= 0.55:
                return True

    creator = str(candidate.get("creator") or "").strip().lower()
    if creator and creator not in ("creator", "youtube creator", "instagram creator", "tiktok creator"):
        recent_creators = [c.lower() for c in ((data.get("recent_creators_by_cat") or {}).get(category_key) or [])[-10:]]
        if creator in recent_creators:
            return True
    return False


def record_used_clip_signatures(clips: list[dict], category_key: str = "general"):
    """Persists clip IDs, URL hashes, normalized titles, and creator handles after rendering so
    subsequent videos in the same category never repeat the same clips or creators."""
    targets = [_history_file()]
    if HISTORY_PATH.resolve() != _history_file().resolve():
        targets.append(HISTORY_PATH)
    for hp in targets:
        hp.parent.mkdir(parents=True, exist_ok=True)
        try:
            data = json.loads(hp.read_text(encoding="utf-8")) if hp.exists() else {}
            if not isinstance(data, dict):
                data = {"used_clip_ids": list(data)}
        except Exception:
            data = {}
        ids = set(data.get("used_clip_ids") or [])
        titles = list(data.get("used_titles") or [])
        by_cat = dict(data.get("recent_creators_by_cat") or {})
        cat_creators = list(by_cat.get(category_key) or [])

        for c in clips:
            if c.get("id"):
                ids.add(str(c["id"]))
            url = str(c.get("url") or "").strip()
            if url:
                ids.add(f"url_{hashlib.md5(url.encode('utf-8')).hexdigest()[:10]}")
            sig = _norm_title_sig(c.get("title", ""))
            if sig and sig not in titles:
                titles.append(sig)
            creator = str(c.get("creator") or "").strip()
            if creator and creator.lower() not in ("creator", "youtube creator", "instagram creator", "tiktok creator"):
                cat_creators.append(creator)

        data["used_clip_ids"] = sorted(ids)[-800:]
        data["used_titles"] = titles[-120:]
        by_cat[category_key] = cat_creators[-18:]
        data["recent_creators_by_cat"] = by_cat
        hp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


CID_DESC_TERMS = (
    "licensed to youtube by", "provided to youtube by", "music in this video",
    "universal music", "warner music", "sony music", "umg", "wmg", "sme",
    "song - ", "song:",
)
YT_HTML_CID_MARKERS = (
    "videoDescriptionMusicSectionRenderer",
    "Licensed to YouTube by",
    "musicWatchMetadataRenderer",
)


def has_youtube_cid_claim(video_id: str) -> tuple[bool, str]:
    """Probes YouTube watch HTML for active Content-ID music/claim cards before downloading."""
    try:
        req = urllib.request.Request(f"https://www.youtube.com/watch?v={video_id}", headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=3) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
        for m in YT_HTML_CID_MARKERS:
            if m in html:
                return True, f"YouTube CID marker '{m}'"
    except Exception:
        pass
    return False, "clean"


RAW_EPISODE_MARKERS = (
    re.compile(r"\b\d{1,2}x\d{1,2}\b", re.I),           # e.g. 07x01, 1x05
    re.compile(r"\bs(?:eason)?\s*\d{1,2}\b", re.I),     # e.g. season 7, s07
    re.compile(r"\be(?:pisode)?\s*\d{1,2}\b", re.I),    # e.g. episode 1, ep 02, ep6
    re.compile(r"\bpart\s*\d{1,2}\b", re.I),            # e.g. part 05
)

RAW_SCENE_DISQUALIFIERS = (
    "full scene", "deleted scene", "clip from", "scene from", "slapping scene",
    "funny scene", "death scene", "ending scene", "opening scene", "promo",
    "teaser trailer", "official promo", "behind the scenes", "behind the scene", "bloopers",
    "interview", "once said", "compilation of", "compilation |", "tv series clip",
    "scene pack", "scenepack", "raw clip", "dialogue scene", "clip compilation",
    "quotes", "thought jane is", "trying to seduce", "threatens", "talks to",
    "confronts", "interrogates", "interrogation", "confession", "arrests",
    "shoots", "kills", "reaction", "review", "recap", "explained", "summary",
    "best lines", "iconic scene", "movie scene", "series scene", "bloopers",
    "bts", "dance practice", "tari tango", "rehearsal", "meme", "pov:", "pov ", "replying to",
)

FAN_EDIT_TITLE_TERMS = (
    "edit", "edits", "editz", "velocity", "amv", "fmv", "montage", "alight motion",
    "after effects", "capcut", "phonk", "hd60fps", "60fps", "remix", "status",
    "badass edit", "sigma edit", "cold edit", "audio edit", "loop edit",
)

SOCIAL_EDIT_HASHTAGS = (
    "#edit", "#edits", "#velocity", "#capcut", "#alightmotion", "#phonk",
    "#reels", "#tiktok", "#tiktokedit", "#instareels", "#sigma", "#badass",
)

RAW_WORD_PATTERNS = (
    re.compile(r"\bscenes?\b", re.I),
    re.compile(r"\bclips?\b", re.I),
    re.compile(r"\bmoments?\b", re.I),
)


def is_genuine_fan_edit(meta: dict, strict: bool = True) -> tuple[bool, str]:
    """Automated strict deterministic rule gate: ensures only real creator edits pass (from YouTube, TikTok, Instagram)
    and strictly rejects raw show scenes, TV cutdowns, and quote compilations.
    Pass strict=False for niche/franchise queries (e.g. The Mentalist) where edit markers may be omitted in titles."""
    title = (meta.get("title") or "").lower()
    desc = (meta.get("description") or "").lower()
    tags = f"{' '.join(meta.get('tags') or [])} {desc}".lower()
    if meta.get("platform") in ("instagram", "tiktok"):
        tags += " #edit #reels #tiktok edit"

    # 1. Reject explicit scene / raw dialogue / review disqualifiers in title
    for dis in RAW_SCENE_DISQUALIFIERS:
        if dis in title:
            return False, f"Disqualified raw scene term: '{dis}'"

    # 2. Check for explicit edit markers in title
    has_edit_in_title = any(re.search(rf"\b{re.escape(term)}\b", title) for term in FAN_EDIT_TITLE_TERMS)

    # 3. Reject raw scene/clip/moment indicators unless explicit edit term is in title
    for pat in RAW_WORD_PATTERNS:
        if pat.search(title) and not has_edit_in_title:
            return False, f"Disqualified: raw scene indicator '{pat.pattern}' without edit in title"

    # 4. Reject raw TV season/episode markers unless explicit edit indicator is in title
    for pat in RAW_EPISODE_MARKERS:
        if pat.search(title) and not has_edit_in_title:
            return False, f"Disqualified: raw episode marker '{pat.pattern}' without edit tag"

    # 5. Mandatory edit signature check (relaxed when strict=False for franchise-specific queries)
    has_social_tag = any(ht in title or ht in tags for ht in SOCIAL_EDIT_HASHTAGS)
    has_edit_in_tags = any(re.search(rf"\b{re.escape(term)}\b", tags) for term in FAN_EDIT_TITLE_TERMS)

    if strict and not (has_edit_in_title or has_social_tag or has_edit_in_tags):
        return False, "Disqualified: missing mandatory fan edit signature (not a creator edit)"

    return True, "ok"


def passes_copyright_prefilter(meta: dict, min_duration: int = 4, check_html: bool = False) -> tuple[bool, str]:
    """Rejects claimed music tracks, active YouTube CID cards, studio music channels, and fake AI trailers."""
    title = (meta.get("title") or "").lower()
    channel = (meta.get("channel") or meta.get("uploader") or meta.get("creator") or "").lower()
    desc = (meta.get("description") or "").lower()
    desc_tags = f"{desc} {' '.join(meta.get('tags') or [])}".lower()

    if meta.get("track") or meta.get("artist") or meta.get("album"):
        return False, f"Content-ID music detected ({meta.get('track')} / {meta.get('artist')})"
    if any(b in channel for b in BLOCKED_CHANNEL_TERMS):
        return False, f"Blocked music/concept channel ({channel})"
    if any(b in title for b in BANNED_TITLE_TERMS):
        return False, f"Blocked title term ({title[:40]})"
    if any(b in desc_tags for b in FAKE_AI_DESC_TERMS):
        return False, "Fake AI / fan-concept footage detected in description/tags"
    if any(c in desc for c in CID_DESC_TERMS):
        return False, "Commercial music / Content-ID credit detected in description"
    dur = meta.get("duration") or 0
    if dur < min_duration or dur > 180:
        return False, f"Duration out of bounds ({dur}s)"
    if check_html and meta.get("id"):
        claimed, why = has_youtube_cid_claim(meta["id"])
        if claimed:
            return False, why
    return True, "ok"


def scout_youtube(query: str, count: int = 5, max_duration: int = 65, min_duration: int = 5, ignore_history: bool = False, strict_edit_filter: bool = True) -> list[dict]:
    """Scouts YouTube via fast flat-playlist extractor + Anti-CID pre-filter.
    Pass strict_edit_filter=False for niche topics (e.g. The Mentalist) where edit markers may be omitted."""
    used = set() if ignore_history else _load_history()
    probe_n = max(count * 6, 25)
    cmd = [
        sys.executable, "-m", "yt_dlp",
        "--flat-playlist",
        "--dump-json",
        "--no-warnings",
        f"ytsearch{probe_n}:{query}",
    ]
    candidates, seen = [], set()
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=45)
        for line in proc.stdout.splitlines():
            if not line.strip():
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            vid = d.get("id")
            if not vid or vid in seen or vid in used or f"yt_{vid}" in used:
                continue
            seen.add(vid)
            
            # Check duration filter (flat-playlist provides duration)
            dur = float(d.get("duration") or 0)
            if dur > 0 and (dur > max_duration or dur < min_duration):
                continue

            views = int(d.get("view_count") or 0)
            # Enforce virality threshold: ranking edits must have meaningful views
            if views > 0 and views < 50:
                continue
            ok, _ = passes_copyright_prefilter(d, min_duration=min_duration, check_html=False)
            if not ok:
                continue
            is_edit, why_edit = is_genuine_fan_edit(d, strict=strict_edit_filter)
            if not is_edit:
                continue
            candidates.append({
                "id": f"yt_{vid}",
                "platform": "youtube",
                "title": d.get("title", ""),
                "creator": d.get("channel") or d.get("uploader") or "Creator",
                "views": int(d.get("view_count") or 0),
                "duration": float(d.get("duration") or 20),
                "url": d.get("url") or d.get("webpage_url") or f"https://youtube.com/watch?v={vid}",
            })
    except Exception as e:
        print(f"[Harvester] YouTube scout skipped ({query[:30]}): {e}", file=sys.stderr)

    candidates.sort(key=lambda x: x["views"], reverse=True)
    return candidates[:count]


def _title_similarity(a: str, b: str) -> float:
    """Simple token-overlap similarity between two titles (0.0-1.0)."""
    ta = set(re.findall(r"[a-z0-9]+", a.lower())) - {"the", "a", "an", "edit", "shorts", "4k", "hd", "and", "of", "in"}
    tb = set(re.findall(r"[a-z0-9]+", b.lower())) - {"the", "a", "an", "edit", "shorts", "4k", "hd", "and", "of", "in"}
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / max(len(ta), len(tb))


def _deduplicate_by_title(candidates: list[dict], threshold: float = 0.80) -> list[dict]:
    """Removes near-duplicate candidates with >threshold title similarity (keeps highest view count)."""
    deduped = []
    for cand in candidates:
        is_dup = False
        for kept in deduped:
            if _title_similarity(cand.get("title", ""), kept.get("title", "")) >= threshold:
                # Keep the one with more views
                if cand.get("views", 0) > kept.get("views", 0):
                    deduped.remove(kept)
                    deduped.append(cand)
                is_dup = True
                break
        if not is_dup:
            deduped.append(cand)
    return deduped


def scout_youtube_innertube(query: str, count: int = 5, max_duration: int = 65, min_duration: int = 5) -> list[dict]:
    """Scouts YouTube via direct InnerTube API (no yt_dlp, no bot-check) — faster and cloud-IP friendly."""
    used = _load_history()
    candidates = []
    seen: set[str] = set()
    try:
        payload = json.dumps({
            "context": {
                "client": {
                    "clientName": "WEB",
                    "clientVersion": "2.20231121.08.00",
                    "hl": "en",
                    "gl": "US",
                }
            },
            "query": query,
            "params": "EgIQAQ==",  # Type=VIDEO filter
        }).encode("utf-8")
        req = urllib.request.Request(
            "https://www.youtube.com/youtubei/v1/search?key=AIzaSyAO_FJ2SlqU8Q4STEHLGCilw_Y9_11qcW8",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "User-Agent": UA,
                "X-YouTube-Client-Name": "1",
                "X-YouTube-Client-Version": "2.20231121.08.00",
            },
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))

        # Navigate InnerTube response tree
        sections = (
            data.get("contents", {})
            .get("twoColumnSearchResultsRenderer", {})
            .get("primaryContents", {})
            .get("sectionListRenderer", {})
            .get("contents", [])
        )
        for section in sections:
            items = section.get("itemSectionRenderer", {}).get("contents", [])
            for item in items:
                vr = item.get("videoRenderer")
                if not vr:
                    continue
                vid = vr.get("videoId", "")
                if not vid or vid in seen or vid in used or f"yt_{vid}" in used:
                    continue
                seen.add(vid)
                title = "".join(
                    r.get("text", "") for r in
                    (vr.get("title", {}).get("runs") or [])
                )
                if not title:
                    continue
                # Duration text e.g. "1:23"
                dur_text = (
                    vr.get("lengthText", {}).get("simpleText")
                    or vr.get("lengthText", {}).get("accessibility", {}).get("accessibilityData", {}).get("label", "")
                    or ""
                )
                dur = 0.0
                m_dur = re.match(r"(\d+):(\d{2})(?::(\d{2}))?", dur_text.strip())
                if m_dur:
                    parts_d = [int(x) for x in m_dur.groups() if x is not None]
                    if len(parts_d) == 2:
                        dur = parts_d[0] * 60 + parts_d[1]
                    elif len(parts_d) == 3:
                        dur = parts_d[0] * 3600 + parts_d[1] * 60 + parts_d[2]
                if dur > 0 and (dur > max_duration or dur < min_duration):
                    continue
                view_text = (
                    vr.get("viewCountText", {}).get("simpleText", "")
                    or vr.get("viewCountText", {}).get("runs", [{}])[0].get("text", "0")
                )
                views = 0
                m_v = re.search(r"([\d,]+)", view_text.replace(",", ""))
                if m_v:
                    try:
                        views = int(m_v.group(1))
                    except Exception:
                        pass
                channel = (
                    (vr.get("ownerText", {}).get("runs") or [{}])[0].get("text", "")
                    or (vr.get("longBylineText", {}).get("runs") or [{}])[0].get("text", "")
                )
                meta = {"id": f"yt_{vid}", "title": title, "channel": channel, "view_count": views, "duration": dur}
                ok, _ = passes_copyright_prefilter(meta, min_duration=min_duration, check_html=False)
                if not ok:
                    continue
                is_edit, _ = is_genuine_fan_edit(meta, strict=True)
                if not is_edit:
                    continue
                candidates.append({
                    "id": f"yt_{vid}",
                    "platform": "youtube",
                    "title": title,
                    "creator": channel or "YouTube Creator",
                    "views": views,
                    "duration": dur or 20.0,
                    "url": f"https://www.youtube.com/watch?v={vid}",
                })
                if len(candidates) >= count:
                    break
            if len(candidates) >= count:
                break
    except Exception as e:
        print(f"[Harvester] InnerTube scout skipped ({query[:30]}): {e}", file=sys.stderr)
    candidates.sort(key=lambda x: x["views"], reverse=True)
    return candidates[:count]



    """Scouts Reddit movie/series memes & clips from last 7d via ArcticShift public API (no 403/429)."""
    used = _load_history()
    results = []
    import time as _time
    after_ts = int(_time.time() - 7 * 86400)
    subs = MEME_SUBREDDITS[:4]
    for sub in subs:
        q_param = f"&title={urllib.parse.quote_plus(topic)}" if topic else ""
        data = []
        urls_to_try = [
            f"https://arctic-shift.photon-reddit.com/api/posts/search?subreddit={sub.lower()}&after={after_ts}&limit=25&sort=desc{q_param}",
            f"https://www.reddit.com/r/{sub}/search.json?q={urllib.parse.quote_plus(topic or 'edit')}&restrict_sr=1&sort=top&t=week&limit=25",
        ]
        for url in urls_to_try:
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "MovieSeriesHarvester/1.0"})
                with urllib.request.urlopen(req, timeout=8) as resp:
                    raw = json.loads(resp.read().decode("utf-8", errors="replace"))
                if isinstance(raw.get("data"), list):
                    data = raw["data"]
                elif isinstance(raw.get("data"), dict):
                    data = [c.get("data", {}) for c in raw["data"].get("children", [])]
                if data:
                    break
            except Exception:
                continue
        for p in data:
            pid = f"rd_{p.get('id')}"
            if p.get("over_18") or pid in used:
                continue
            is_vid = bool(p.get("is_video"))
            media_url = p.get("url_overridden_by_dest") or p.get("url") or ""
            is_img = bool(re.search(r"\.(jpg|jpeg|png|webp)$", media_url, re.I))
            if video_only and not is_vid:
                continue
            if not is_vid and not is_img:
                continue
            results.append({
                "id": pid,
                "platform": "reddit",
                "media_type": "video" if is_vid else "image",
                "title": p.get("title", ""),
                "creator": f"u/{p.get('author', 'redditor')} (r/{p.get('subreddit', sub)})",
                "views": int(p.get("score") or 0) * 100 + int(p.get("num_comments") or 0) * 300,
                "duration": float((p.get("media") or {}).get("reddit_video", {}).get("duration") or 12),
                "url": f"https://www.reddit.com{p.get('permalink', '')}" if is_vid else media_url,
            })
    results.sort(key=lambda x: x["views"], reverse=True)
    return results[:count]


def scout_instagram_reels(query: str, count: int = 3, ignore_history: bool = False) -> list[dict]:
    """Scouts viral Instagram Reels via dedicated proxy_harvester (agent-reach + DDG Lite + Bing RSS)."""
    used = set() if ignore_history else _load_history()
    try:
        from proxy_harvester import scout_instagram_robust
        return scout_instagram_robust(query, count=count, used_ids=used)
    except Exception as e:
        print(f"[Harvester] Instagram scout error: {e}", file=sys.stderr)
        return []


def scout_tiktok_videos(query: str, count: int = 3, ignore_history: bool = False) -> list[dict]:
    """Scouts viral TikTok edits via dedicated proxy_harvester (TikWM proxied + agent-reach + DDG/Bing)."""
    used = set() if ignore_history else _load_history()
    try:
        from proxy_harvester import scout_tiktok_robust
        return scout_tiktok_robust(query, count=count, used_ids=used)
    except Exception as e:
        print(f"[Harvester] TikTok scout error: {e}", file=sys.stderr)
        return []


def scout_tiktok_public(query: str, count: int = 3) -> list[dict]:
    """Compatibility wrapper dispatching to scout_tiktok_videos."""
    return scout_tiktok_videos(query, count=count)


def _fetch_rotating_proxies(limit: int = 5) -> list[str]:
    """Returns health-checked, verified live rotating HTTPS proxies via proxy_harvester."""
    try:
        from proxy_harvester import get_working_proxies
        return get_working_proxies(limit=limit)
    except Exception:
        return []


def download_social_url(url: str, tag_id: str, out_dir: Path | None = None, browser_cookies: str = "") -> Path | None:
    """Downloads a public YouTube, TikTok, Reddit, Instagram Reel, or Facebook Watch video via universal_downloader."""
    target_dir = out_dir or INPUT_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    safe_id = re.sub(r"[^A-Za-z0-9_\-]", "_", tag_id)[:48]
    out_mp4 = target_dir / f"{safe_id}.mp4"
    if out_mp4.exists() and out_mp4.stat().st_size > 20_000:
        used = _load_history()
        used.add(candidate["id"])
        _save_history(used)
        return out_mp4

    try:
        from universal_downloader import download_video
        res = download_video(url, out_mp4, browser_cookies=browser_cookies)
        if res and res.exists() and res.stat().st_size > 20_000:
            used = _load_history()
            used.add(tag_id)
            _save_history(used)
            return res
    except Exception as e:
        print(f"[Harvester] Universal downloader error ({safe_id}): {e}", file=sys.stderr)
    return None


def download_clip(candidate: dict, out_dir: Path | None = None, browser_cookies: str = "") -> Path | None:
    target_dir = out_dir or INPUT_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    safe_id = re.sub(r"[^A-Za-z0-9_\-]", "_", candidate["id"])[:48]
    out_mp4 = target_dir / f"{safe_id}.mp4"
    if out_mp4.exists() and out_mp4.stat().st_size > 20_000:
        used = _load_history()
        used.add(candidate["id"])
        _save_history(used)
        return out_mp4

    if candidate.get("direct_mp4"):
        try:
            req = urllib.request.Request(candidate["url"], headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=30) as resp:
                out_mp4.write_bytes(resp.read())
            if out_mp4.stat().st_size > 20_000:
                used = _load_history()
                used.add(candidate["id"])
                _save_history(used)
                return out_mp4
        except Exception as e:
            print(f"[Harvester] Direct MP4 download skipped ({safe_id}): {e}", file=sys.stderr)
            return None

    return download_social_url(candidate["url"], candidate["id"], target_dir, browser_cookies=browser_cookies)


def _matches_topic(candidate: dict, required_topic: str, allowed_entities: list[str] | None = None) -> bool:
    if not required_topic and not allowed_entities:
        return True
    # Match against title + description (NOT creator handle alone, which causes @unreal.files false positives)
    hay = f"{candidate.get('title', '')} {candidate.get('description', '')}".lower()
    if candidate.get("platform") in ("instagram", "tiktok") and any(t in hay for t in [ent.lower() for ent in (allowed_entities or [required_topic])]):
        return True

    # Check ensemble / allowed character entities first (e.g. Kimball Cho, Teresa Lisbon, Patrick Jane)
    if allowed_entities:
        for ent in allowed_entities:
            ent_tokens = [t for t in re.findall(r"[a-z0-9]+", ent.lower()) if len(t) >= 3]
            if ent_tokens and all(t in hay for t in ent_tokens):
                return True

    clean_req = re.sub(r"\b(?:Ep|Episode|Season|Part|Vol)\.?\s*\d+\b", "", required_topic, flags=re.I).strip()
    stop = {"the", "and", "for", "with", "from", "edit", "edits", "shorts", "song", "trend"}
    tokens = [t for t in re.findall(r"[a-z0-9]+", (clean_req or required_topic).lower()) if len(t) >= 3 and t not in stop]
    if not tokens:
        return True
    # Require ALL tokens for 1-2 word topics (e.g. 'Squid Game', 'Breaking Bad'), >=2 for longer titles
    need_hits = len(tokens) if len(tokens) <= 2 else max(2, len(tokens) - 1)
    return sum(1 for t in tokens if t in hay) >= need_hits


def scout_fb_ig_fallback(query: str, count: int = 3) -> list[dict]:
    """Fallback scout discovering public Instagram Reels & Facebook Reels/Watch links via RSS/search index."""
    used = _load_history()
    results = []
    for platform, site_q in (
        ("instagram", f"site:instagram.com/reel {query}"),
        ("facebook", f"(site:facebook.com/reel OR site:facebook.com/watch) {query}"),
    ):
        try:
            url = "https://www.bing.com/search?format=rss&q=" + urllib.parse.quote_plus(site_q)
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=10) as resp:
                xml_text = resp.read().decode("utf-8", errors="replace")
            import xml.etree.ElementTree as ET
            for item in ET.fromstring(xml_text).findall(".//item")[:count * 3]:
                link = (item.findtext("link") or "").strip()
                title = (item.findtext("title") or query).strip()
                if f"{platform}.com/" not in link.lower():
                    continue
                cid = f"{platform[:2]}_{hashlib.md5(link.encode('utf-8')).hexdigest()[:10]}"
                if link and cid not in used:
                    results.append({
                        "id": cid, "platform": platform, "title": title[:90],
                        "creator": f"{platform.title()} Creator", "views": 1000,
                        "duration": 15.0, "url": link,
                    })
        except Exception as e:
            print(f"[Harvester] {platform} fallback skipped: {e}", file=sys.stderr)
    return results[:count]


def harvest_video_pack(
    queries: list[str],
    target_count: int = 3,
    max_duration: int = 65,
    min_duration: int = 5,
    platforms: tuple[str, ...] = ("youtube", "tiktok", "reddit", "facebook", "instagram"),
    extra_urls: list[str] | None = None,
    browser_cookies: str = "",
    required_topic: str = "",
    niche_context: str = "Live-Action Movies, Series & Cinema",
    allowed_entities: list[str] | None = None,
) -> list[dict]:
    """Harvests N distinct copyright-screened clips across YouTube, TikTok, Reddit, and optional IG/FB URLs."""
    picked, seen_ids = [], set()

    # Optional explicit Instagram/Facebook/TikTok/YouTube URLs supplied by user or scout
    for idx, u in enumerate(extra_urls or [], 1):
        if len(picked) >= target_count:
            break
        cid = f"url_{idx}_{hashlib.md5(u.encode('utf-8')).hexdigest()[:10]}"
        path = download_social_url(u, cid, browser_cookies=browser_cookies)
        if path:
            picked.append({
                "id": cid, "platform": "social_url", "title": f"Clip {idx}",
                "creator": "Social Creator", "views": 0, "duration": 15.0,
                "url": u, "local_path": str(path),
            })
            seen_ids.add(cid)

    pool: list[dict] = []
    for q in queries:
        if "youtube" in platforms:
            pool.extend(scout_youtube(q, count=target_count, max_duration=max_duration, min_duration=min_duration))
        if len(pool) >= target_count * 2:
            break
        if "instagram" in platforms:
            pool.extend(scout_instagram_reels(q, count=2))
        if "tiktok" in platforms:
            pool.extend(scout_tiktok_videos(q, count=2))
        if len(pool) >= target_count * 3:
            break

    # Multi-Platform interleaving: balance candidates across Instagram, TikTok, and YouTube
    by_platform: dict[str, list[dict]] = {}
    for c in pool:
        plat = c.get("platform", "youtube")
        by_platform.setdefault(plat, []).append(c)
    for plat in by_platform:
        by_platform[plat].sort(key=lambda x: x.get("views", 0), reverse=True)

    interleaved = []
    max_len = max((len(v) for v in by_platform.values()), default=0)
    for i in range(max_len):
        for plat in ("youtube", "instagram", "reddit", "facebook", "tiktok"):
            if plat in by_platform and i < len(by_platform[plat]):
                interleaved.append(by_platform[plat][i])

    for c in interleaved:
        if len(picked) >= target_count:
            break
        if c["id"] in seen_ids or not _matches_topic(c, required_topic, allowed_entities):
            continue
        is_edit, why_edit = is_genuine_fan_edit(c)
        if not is_edit:
            print(f"[Harvester] Rule Rejected non-edit ({c['id']}): {why_edit}")
            continue
        path = download_clip(c, browser_cookies=browser_cookies)
        if path:
            seen_ids.add(c["id"])
            c["local_path"] = str(path)
            picked.append(c)
            print(f"[Harvester] Ready ({len(picked)}/{target_count}) [{c['platform'].upper()}]: {c['title'][:50]} [{c['views']:,}]")

    # Automatic expansion if we still need clips to hit target_count
    if len(picked) < target_count and required_topic:
        print(f"[Harvester] Target count {target_count} not reached ({len(picked)} picked). Expanding queries...")
        entities = allowed_entities or [required_topic]
        expansion_queries = []
        for ent in entities:
            expansion_queries.extend([
                f"{ent} edit #shorts",
                f"{ent} edit shorts",
                f"{ent} badass edit #shorts",
                f"{ent} cold edit #shorts",
                f"{ent} sigma edit #shorts",
                f"{ent} 4k edit #shorts",
                f"The Mentalist {ent} edit shorts" if "Mentalist" not in ent else f"{ent} edit shorts",
            ])
        exp_pool = []
        for eq in expansion_queries:
            if len(picked) + len(exp_pool) >= target_count * 3:
                break
            if "instagram" in platforms:
                exp_pool.extend(scout_instagram_reels(eq, count=2))
            if "tiktok" in platforms:
                exp_pool.extend(scout_tiktok_videos(eq, count=2))
            if "youtube" in platforms:
                exp_pool.extend(scout_youtube(eq, count=3, max_duration=max_duration, min_duration=min_duration))
        exp_pool.sort(key=lambda x: x.get("views", 0), reverse=True)
        for c in exp_pool:
            if len(picked) >= target_count:
                break
            if c["id"] in seen_ids or not _matches_topic(c, required_topic, allowed_entities):
                continue
            is_edit, why_edit = is_genuine_fan_edit(c)
            if not is_edit:
                continue
            path = download_clip(c, browser_cookies=browser_cookies)
            if path:
                seen_ids.add(c["id"])
                c["local_path"] = str(path)
                picked.append(c)
                print(f"[Harvester] Ready ({len(picked)}/{target_count}) [{c['platform']}]: {c['title'][:50]} [{c['views']:,}]")

    return picked


def fetch_trending_bgm(style: str = "phonk", out_dir: Path | None = None) -> Path | None:
    """Downloads a real trending no-copyright BGM track via yt_dlp (verified no CID track/artist tag)."""
    bgm_dir = out_dir or (ROOT / "assets" / "bgm")
    bgm_dir.mkdir(parents=True, exist_ok=True)
    out_wav = bgm_dir / f"trending_{style}.wav"
    if out_wav.exists() and out_wav.stat().st_size > 200_000:
        return out_wav

    queries = {
        "phonk": [
            "no copyright brazilian phonk slowed reverb edit bgm",
            "copyright free phonk montage edit music 2026",
        ],
        "rock": ["no copyright dark cinematic rock trailer music"],
        "ambient": ["no copyright dark ambient slowed reverb edit music"],
    }.get(style, ["no copyright viral edit music"])

    for q in queries:
        cmd = [
            sys.executable, "-m", "yt_dlp",
            "--dump-json", "--no-playlist", "--no-warnings",
            "--match-filter", "duration >= 25 & duration <= 240",
            f"ytsearch8:{q}",
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=35)
            cands = []
            for line in proc.stdout.splitlines():
                if not line.strip():
                    continue
                d = json.loads(line)
                # Must have NO commercial music metadata AND NO active YouTube Content-ID card
                if d.get("track") or d.get("artist") or d.get("album"):
                    continue
                if any(b in (d.get("channel") or "").lower() for b in BLOCKED_CHANNEL_TERMS):
                    continue
                if d.get("id") and has_youtube_cid_claim(d["id"])[0]:
                    continue
                cands.append((int(d.get("view_count") or 0), d.get("webpage_url") or "", d.get("title") or ""))
            cands.sort(reverse=True)
            for views, url, title in cands[:3]:
                if not url:
                    continue
                dl = subprocess.run(
                    [
                        sys.executable, "-m", "yt_dlp", "-f", "bestaudio/best",
                        "-x", "--audio-format", "wav", "--no-warnings",
                        "-o", str(bgm_dir / f"trending_{style}.%(ext)s"), url,
                    ],
                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
                )
                if dl.returncode == 0 and out_wav.exists() and out_wav.stat().st_size > 200_000:
                    print(f"[BGM] Ready ({style}): {title[:55]} [{views:,} views] -> {out_wav.name}")
                    return out_wav
        except Exception as e:
            print(f"[BGM] Fetch skipped ({q[:30]}): {e}", file=sys.stderr)
    return None


def harvest_intro_hook(topic: str, hook_url: str = "", browser_cookies: str = "", exclude_ids: set[str] | None = None) -> dict | None:
    """Gets a 3s high-retention intro edit hook (explicit IG Reel URL -> local assets/hooks -> live viral edit)."""
    excluded = exclude_ids or set()
    # 1. Explicit Instagram Reel / TikTok / YouTube hook URL
    if hook_url:
        p = download_social_url(hook_url, f"hook_{abs(hash(hook_url)) % 100000}", browser_cookies=browser_cookies)
        if p:
            return {"id": "custom_hook", "platform": "instagram", "title": f"{topic} Hook Edit", "creator": "IG Creator", "url": hook_url, "local_path": str(p), "duration": 10.0}

    # 2. Local dropped Instagram reels in assets/hooks/ (auto-rotates)
    hooks_dir = ROOT / "assets" / "hooks"
    if hooks_dir.exists():
        local_hooks = sorted(hooks_dir.glob("*.mp4"))
        if local_hooks:
            chosen = local_hooks[abs(hash(topic)) % len(local_hooks)]
            return {"id": chosen.stem, "platform": "local_ig_hook", "title": chosen.stem, "creator": "IG Hook", "url": "", "local_path": str(chosen), "duration": 10.0}

    # 3. Autonomous viral edit hook (distinct from main clips)
    hook_queries = [f"{topic} edit 4k shorts", f"{topic} instagram reel edit", f"{topic} viral edit"]
    found = harvest_video_pack(
        hook_queries, target_count=3, max_duration=45,
        platforms=("instagram", "tiktok", "youtube"),
        browser_cookies=browser_cookies, required_topic=topic,
    )
    for item in found:
        if item["id"] not in excluded:
            print(f"[Hook] Auto-selected distinct viral edit hook: {item['title'][:55]}")
            return item
    return None
