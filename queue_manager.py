"""
Production-Grade Publishing Queue & Scheduling Engine.
Enforces YouTube Shorts Scheduling Rules:
1. STRICTLY 1 VIDEO PER DAY.
2. Scheduled at Daily Prime-Time: 7:30 PM IST (14:00 UTC).
3. Strictly adheres to our 4-Group Rotating Format:
   - Day 1: Cinema Group (12 Genres, dynamic virality score)
   - Day 2: TV & Web Series Group (100% dynamic series discovery)
   - Day 3: The Mentalist Flagship Pillar (STRICTLY LOCKED FOREVER)
   - Day 4: Song Trend Edits (Zero Voiceover, 3 rotating subcategories)
4. Maintains a FIFO / Calendar release queue in state/upload_queue.json.
5. Prevents double-booking any calendar date.
"""

from __future__ import annotations

import datetime
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent
STATE_DIR = ROOT / "state"
STATE_DIR.mkdir(parents=True, exist_ok=True)
QUEUE_FILE = STATE_DIR / "upload_queue.json"

# Strict Single Daily Prime-Time Window (7:30 PM IST / 14:00 UTC)
DAILY_SLOT_HOUR_UTC = 14
DAILY_SLOT_MINUTE_UTC = 0
DAILY_SLOT_LABEL_IST = "7:30 PM IST"


def load_upload_queue() -> dict:
    if QUEUE_FILE.exists():
        try:
            return json.loads(QUEUE_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {
        "scheduled_slots": [],  # List of ISO timestamp strings already reserved
        "queue": [],            # List of queued video entries
        "last_upload_date_utc": None,
    }


def save_upload_queue(queue_data: dict):
    QUEUE_FILE.write_text(json.dumps(queue_data, indent=2, ensure_ascii=False), encoding="utf-8")


def classify_pillar_group(title: str, pillar_hint: str = "") -> str:
    """Classifies a video into A (Cinema), B (TV/Series), C (The Mentalist), or D (Song Trends)."""
    text = f"{pillar_hint} {title}".lower()
    if "day 3" in text or "mentalist" in text or "patrick jane" in text:
        return "C"
    if "day 4" in text or "song" in text or any(k in text for k in ("heartless", "paparazzi", "stateside", "gimme more", "breathe", "viral edit moments")):
        return "D"
    if "day 2" in text or any(k in text for k in ("tv series", "my demon", "squid game", "suits", "wolf pack", "niccol", "baby")):
        return "B"
    return "A"


def sync_live_youtube_schedule(token_path: Path = ROOT / "config" / "youtube_token.json") -> List[dict]:
    """Queries live YouTube Data API for all currently scheduled future videos so local
    queue_manager never double-books or loses sync with YouTube Studio."""
    if not token_path.exists():
        return []
    try:
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        from googleapiclient.discovery import build

        creds = Credentials.from_authorized_user_file(str(token_path))
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            token_path.write_text(creds.to_json(), encoding="utf-8")
        yt = build("youtube", "v3", credentials=creds)
        ch = yt.channels().list(part="contentDetails", mine=True).execute()
        uploads_pl = ch["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
        pl_items = yt.playlistItems().list(part="contentDetails", playlistId=uploads_pl, maxResults=50).execute()
        vids = [it["contentDetails"]["videoId"] for it in pl_items.get("items", [])]
        if not vids:
            return []
        vinfo = yt.videos().list(part="snippet,status", id=",".join(vids[:50])).execute()
        live_items = []
        now = datetime.datetime.now(datetime.timezone.utc)
        for v in vinfo.get("items", []):
            st = v.get("status", {})
            pub = st.get("publishAt")
            if pub:
                try:
                    pub_dt = datetime.datetime.strptime(pub[:19] + "Z", "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
                    if pub_dt >= now - datetime.timedelta(days=1):
                        title = (v.get("snippet") or {}).get("title", "")
                        live_items.append({
                            "video_id": v["id"],
                            "publish_at": pub[:19] + "Z",
                            "title": title,
                            "group": classify_pillar_group(title),
                            "scheduled": True,
                        })
                except Exception:
                    pass
        if live_items:
            q_data = load_upload_queue()
            live_dates = {it["publish_at"] for it in live_items}
            existing_slots = set(q_data.get("scheduled_slots", []))
            q_data["scheduled_slots"] = sorted(existing_slots | live_dates)
            save_upload_queue(q_data)
        return sorted(live_items, key=lambda x: x["publish_at"])
    except Exception as e:
        logger.debug(f"[Queue Manager] Live YouTube schedule sync skipped: {e}")
        return []


def get_next_available_slot_utc(
    min_lead_time_minutes: int = 45,
    persist: bool = True,
    extra_reserved_dates: set[str] | None = None,
    scan_window_days: int = 14,
    sync_youtube: bool = True,
) -> Tuple[str, str]:
    """
    14-Day Plan Scanner & 1-Video-Per-Day Enforcer:
    1. Syncs with live YouTube Studio scheduled videos (if OAuth available) + local upload_queue.json.
    2. Scans the upcoming 14-day window (today .. today+13) for the earliest open calendar date.
    3. If ALL 14 days already have a video scheduled, takes the last scheduled video date and schedules
       on (last_scheduled_date + 1 day) at 7:30 PM IST (14:00 UTC).
    4. NEVER schedules 2 videos on the same calendar date.
    """
    if sync_youtube:
        sync_live_youtube_schedule()

    q_data = load_upload_queue()
    reserved_dates = {s[:10] for s in q_data.get("scheduled_slots", []) if s}
    for entry in q_data.get("queue", []):
        pub = entry.get("publish_at") or entry.get("assigned_slot_utc")
        if pub and len(pub) >= 10:
            reserved_dates.add(pub[:10])
    if extra_reserved_dates:
        reserved_dates.update(extra_reserved_dates)

    # Also reserve slots from rendered metadata in output/
    output_dir = ROOT / "output"
    if output_dir.exists():
        for mf in output_dir.glob("*_metadata.json"):
            try:
                mdata = json.loads(mf.read_text(encoding="utf-8"))
                r_slot = mdata.get("recommended_slot_utc") or mdata.get("publish_at_utc")
                if r_slot and len(r_slot) >= 10:
                    reserved_dates.add(r_slot[:10])
            except Exception:
                pass

    now = datetime.datetime.now(datetime.timezone.utc)
    today = now.date()

    # Step 1: Scan the 14-day upcoming window for any empty calendar spot
    chosen_date = None
    for offset in range(scan_window_days):
        cand_date = today + datetime.timedelta(days=offset)
        cand_dt = datetime.datetime(
            cand_date.year, cand_date.month, cand_date.day,
            DAILY_SLOT_HOUR_UTC, DAILY_SLOT_MINUTE_UTC, 0, tzinfo=datetime.timezone.utc
        )
        d_str = cand_date.strftime("%Y-%m-%d")
        if cand_dt > now + datetime.timedelta(minutes=min_lead_time_minutes) and d_str not in reserved_dates:
            chosen_date = cand_date
            break

    # Step 2: If no spot is left inside the 14-day window, schedule right after the last scheduled video
    if chosen_date is None:
        future_dates = []
        for d_str in reserved_dates:
            try:
                d_obj = datetime.datetime.strptime(d_str[:10], "%Y-%m-%d").date()
                future_dates.append(d_obj)
            except Exception:
                pass
        last_date = max(future_dates) if future_dates else (today + datetime.timedelta(days=scan_window_days - 1))
        chosen_date = max(last_date + datetime.timedelta(days=1), today + datetime.timedelta(days=1))
        while chosen_date.strftime("%Y-%m-%d") in reserved_dates:
            chosen_date += datetime.timedelta(days=1)

    candidate_dt = datetime.datetime(
        chosen_date.year, chosen_date.month, chosen_date.day,
        DAILY_SLOT_HOUR_UTC, DAILY_SLOT_MINUTE_UTC, 0, tzinfo=datetime.timezone.utc
    )
    candidate_iso = candidate_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    if persist:
        all_slots = set(q_data.get("scheduled_slots", []))
        all_slots.add(candidate_iso)
        q_data["scheduled_slots"] = sorted([
            s for s in all_slots
            if datetime.datetime.strptime(s[:19] + "Z", "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc) >= now - datetime.timedelta(days=2)
        ])
        save_upload_queue(q_data)

    ist_label = f"{chosen_date.strftime('%b %d')} @ {DAILY_SLOT_LABEL_IST}"
    return candidate_iso, ist_label


def get_next_available_daily_slot_utc(reserve_buffer_hours: int = 4) -> str:
    """Backward compatibility wrapper returning just the slot ISO string."""
    slot_iso, _ = get_next_available_slot_utc(min_lead_time_minutes=reserve_buffer_hours * 60)
    return slot_iso


def register_video_in_queue(video_path: Path, meta: dict, day_type: str) -> dict:
    """
    Registers a rendered video in the upload calendar queue,
    assigning it the next available daily prime-time slot (1 video per day).
    """
    assigned_slot, ist_label = get_next_available_slot_utc()
    meta["publish_at_utc"] = assigned_slot
    meta["recommended_slot_utc"] = assigned_slot

    q_data = load_upload_queue()
    entry = {
        "video_path": str(video_path),
        "day_type": day_type,
        "title": meta.get("title", ""),
        "assigned_slot_utc": assigned_slot,
        "assigned_slot_ist": ist_label,
        "created_at_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "status": "queued_for_schedule",
    }
    q_data["queue"].append(entry)
    save_upload_queue(q_data)

    logger.info(f"[Queue Manager] Video '{video_path.name}' assigned unique slot: {assigned_slot} ({ist_label})")
    return entry


def preempt_and_reschedule_for_breaking_event(
    breaking_entry: dict,
    target_slot_iso: str | None = None,
    sync_youtube: bool = False,
) -> dict:
    """
    FAST-TRACK BREAKING EVENT PRE-EMPTION:
    Inserts a high-urgency breaking video into the earliest upcoming prime-time slot (e.g. Nov 25 or 26)
    and shifts all subsequent scheduled videos forward by 1 calendar day (+24h).
    Ensures 0 lost videos, 0 double-booked calendar dates, and updates YouTube schedules.
    """
    q_data = load_upload_queue()
    queue = q_data.get("queue", [])

    now = datetime.datetime.now(datetime.timezone.utc)
    if not target_slot_iso:
        # Default to tomorrow's or day after tomorrow's prime-time slot (e.g. Nov 25)
        # Find earliest slot >= now + 12h
        earliest_dt = (now + datetime.timedelta(days=1)).replace(
            hour=DAILY_SLOT_HOUR_UTC, minute=DAILY_SLOT_MINUTE_UTC, second=0, microsecond=0
        )
        target_slot_iso = earliest_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    logger.info(f"[Queue Manager] 🚨 PRE-EMPTION TRIGGERED for Breaking Event: '{breaking_entry.get('title')}'")
    logger.info(f"[Queue Manager] Target Slot: {target_slot_iso}. Shifting all subsequent slots forward by 1 day...")

    target_dt = datetime.datetime.strptime(target_slot_iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)

    # 1. Shift existing queue items forward by 1 day
    for item in queue:
        pub_iso = item.get("publish_at") or item.get("assigned_slot_utc")
        if not pub_iso:
            continue
        try:
            pub_dt = datetime.datetime.strptime(pub_iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
            if pub_dt >= target_dt:
                new_dt = pub_dt + datetime.timedelta(days=1)
                new_iso = new_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
                new_label = f"{new_dt.strftime('%b %d')} @ {DAILY_SLOT_LABEL_IST}"
                logger.info(f"  ↪ Shifting '{item.get('title', item.get('video_id'))}' from {pub_iso} -> {new_iso}")
                if "publish_at" in item:
                    item["publish_at"] = new_iso
                if "assigned_slot_utc" in item:
                    item["assigned_slot_utc"] = new_iso
                    item["assigned_slot_ist"] = new_label
                item["rescheduled_reason"] = f"Preempted by breaking event '{breaking_entry.get('title')}'"

                # Update live YouTube schedule if video_id exists and sync_youtube is True
                vid_id = item.get("video_id")
                if sync_youtube and vid_id:
                    try:
                        from metadata_uploader import reschedule_youtube_video
                        reschedule_youtube_video(vid_id, new_iso)
                    except Exception as e:
                        logger.warning(f"  ! YouTube schedule update skipped for {vid_id}: {e}")
        except Exception as e:
            logger.warning(f"  ! Error shifting queue entry: {e}")

    # 2. Assign breaking video to the target slot
    breaking_entry["publish_at"] = target_slot_iso
    breaking_entry["assigned_slot_utc"] = target_slot_iso
    breaking_entry["assigned_slot_ist"] = f"{target_dt.strftime('%b %d')} @ {DAILY_SLOT_LABEL_IST}"
    breaking_entry["priority"] = "BREAKING_CULTURAL_EVENT"
    breaking_entry["scheduled"] = True
    breaking_entry["uploaded_at_utc"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")

    # Insert breaking entry into queue right at the pre-empted position
    queue.append(breaking_entry)
    q_data["queue"] = queue

    # 3. Rebuild scheduled_slots set
    all_slots = set()
    for item in queue:
        slot = item.get("publish_at") or item.get("assigned_slot_utc")
        if slot:
            all_slots.add(slot)
    q_data["scheduled_slots"] = sorted(list(all_slots))
    save_upload_queue(q_data)

    logger.info(f"[Queue Manager] ✅ Breaking Video successfully scheduled into {target_slot_iso}!")
    return breaking_entry


def rebalance_future_youtube_schedule(start_date_str: str = "2026-12-04", apply_to_youtube: bool = True) -> List[dict]:
    """
    Scans all live scheduled videos on YouTube Studio >= start_date_str, eliminates all double/triple
    bookings, and rearranges them strictly 1 video per day (7:30 PM IST / 14:00 UTC) in Group A -> B -> C -> D order.
    """
    live_items = sync_live_youtube_schedule()
    before_items = [it for it in live_items if it["publish_at"][:10] < start_date_str]
    target_items = [it for it in live_items if it["publish_at"][:10] >= start_date_str]
    if not target_items:
        return []

    buckets = {"A": [], "B": [], "C": [], "D": []}
    for it in target_items:
        g = classify_pillar_group(it.get("title", ""))
        it["group"] = g
        buckets[g].append(it)

    # Round-robin Group A -> B -> C -> D while preserving relative order inside each group
    ordered = []
    while any(buckets.values()):
        for g in ("A", "B", "C", "D"):
            if buckets[g]:
                ordered.append(buckets[g].pop(0))

    start_d = datetime.datetime.strptime(start_date_str, "%Y-%m-%d").date()
    reassigned = []
    from metadata_uploader import reschedule_youtube_video

    for idx, it in enumerate(ordered):
        d = start_d + datetime.timedelta(days=idx)
        new_iso = f"{d.strftime('%Y-%m-%d')}T{DAILY_SLOT_HOUR_UTC:02d}:{DAILY_SLOT_MINUTE_UTC:02d}:00Z"
        changed = (it["publish_at"] != new_iso)
        if apply_to_youtube and changed:
            reschedule_youtube_video(it["video_id"], new_iso)
        it["publish_at"] = new_iso
        it["assigned_slot_utc"] = new_iso
        it["pillar"] = f"Group {it['group']}"
        reassigned.append(it)

    # Rebuild upload_queue.json cleanly with 100% 1-per-day slots
    q_data = load_upload_queue()
    older_entries = [e for e in q_data.get("queue", []) if (e.get("publish_at") or e.get("assigned_slot_utc") or "")[:10] < before_items[0]["publish_at"][:10]] if before_items else []
    q_data["queue"] = older_entries + before_items + reassigned
    q_data["scheduled_slots"] = sorted({e.get("publish_at") or e.get("assigned_slot_utc") for e in q_data["queue"] if (e.get("publish_at") or e.get("assigned_slot_utc"))})
    save_upload_queue(q_data)
    return reassigned


if __name__ == "__main__":
    print("Testing 1-Video-Per-Day Sequential Scheduling across the 4-Day Format:")
    cadence = ["Day 3: The Mentalist Pillar", "Day 4: Song Trend Edits", "Day 1: Cinema Group", "Day 2: TV Series Group"]
    simulated = set()
    for i in range(1, 9):
        pillar = cadence[(i - 1) % len(cadence)]
        iso_slot, ist_str = get_next_available_slot_utc(min_lead_time_minutes=30, persist=False, extra_reserved_dates=simulated)
        simulated.add(iso_slot[:10])
        print(f"  Video #{i:02d} [{pillar}] -> Scheduled: {iso_slot} ({ist_str})")
