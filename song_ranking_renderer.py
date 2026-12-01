"""
Song Edit Ranking Renderer (Reference: https://youtube.com/shorts/W3iVcOGJLWM).
- One Song / Trend, Multiple Creator Edits Ranked.
- NO VOICEOVER.
- Full uncropped vertical blurred composite.
- Prominent top banner (e.g. 'RANKING THE BEST PAPARAZZI TREND EDITS').
- Left-side ranking countdown badge (#3 -> #2 -> #1) with view count badge.
- On-screen editor credit badge (e.g. 'Edit by @Creator').
- Continuous master song audio with smooth crossfades between clips.
"""

from __future__ import annotations

import logging
import math
import os
import subprocess
from pathlib import Path
from typing import List, Optional

from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent
TEMP_DIR = ROOT / "temp"
TEMP_DIR.mkdir(parents=True, exist_ok=True)
FFMPEG = "ffmpeg"


def _get_video_encoder_flags() -> list[str]:
    try:
        from dsp_renderer import _get_video_encoder_flags as g_flags
        return g_flags()
    except Exception:
        return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "19"]


def _get_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    font_paths = [
        str(ROOT / "assets" / "fonts" / "Anton-Regular.ttf"),
        "C:/Windows/Fonts/impact.ttf",
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ]
    for p in font_paths:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _format_views(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M VIEWS"
    elif n >= 1_000:
        return f"{n / 1_000:.0f}K VIEWS"
    return f"{n} VIEWS"


def create_song_ranking_overlay(
    banner_title: str,
    rank: int,
    total: int,
    views: int,
    creator: str,
    out_png: Path,
    handle: str = "@OtakuSnapster",
) -> Path:
    """
    Clean organic song ranking overlay (zero boxy tech-pills or generic placeholders):
    1. Top Stacked Header: Crisp outlined cinema typography in ivory + warm gold.
    2. Minimalist Left Rank Counter: Clean '01 / 03' + real view count if authentic (hides 20000 placeholder).
    3. Bottom Center Attribution: @OtakuSnapster + real creator credit (never '@INSTAGRAM CREATOR').
    """
    w, h = 1080, 1920
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)

    # 1. Top Stacked Header (Clean filmic typography — zero boxy clutter)
    words = banner_title.upper().split()
    line1 = " ".join(words[:4])
    line2 = " ".join(words[4:]) if len(words) > 4 else ""

    if line2:
        draw.text((w // 2, 118), line1, font=_get_font(48, bold=True), fill=(248, 245, 238), anchor="mm", stroke_width=5, stroke_fill=(0, 0, 0))
        draw.text((w // 2, 178), line2, font=_get_font(52, bold=True), fill=(235, 185, 70), anchor="mm", stroke_width=5, stroke_fill=(0, 0, 0))
    else:
        draw.text((w // 2, 145), line1, font=_get_font(54, bold=True), fill=(235, 185, 70), anchor="mm", stroke_width=5, stroke_fill=(0, 0, 0))

    # 2. Minimalist Organic Rank Indicator (Top-Left Safe Zone, No Boxy Pills)
    rank_colors = {
        1: (255, 215, 70),   # Warm Gold
        2: (230, 235, 245),  # Silver Ivory
        3: (225, 155, 95),   # Warm Bronze
    }
    num_col = rank_colors.get(rank, (245, 245, 245))
    rank_str = f"0{rank}" if rank < 10 else f"{rank}"
    total_str = f"0{total}" if total < 10 else f"{total}"
    draw.text((70, 275), rank_str, font=_get_font(62, bold=True), fill=num_col, anchor="lm", stroke_width=5, stroke_fill=(0, 0, 0))
    draw.text((152, 278), f"/ {total_str}", font=_get_font(34, bold=False), fill=(210, 210, 215, 220), anchor="lm", stroke_width=3, stroke_fill=(0, 0, 0))

    # Only display real view count (skip synthetic 20000 / 25000 / 1000 scout defaults)
    if views > 0 and views not in (1000, 15000, 20000, 25000, 30000):
        views_txt = _format_views(views)
        draw.text((238, 278), f"•  {views_txt}", font=_get_font(30, bold=True), fill=(235, 185, 70), anchor="lm", stroke_width=4, stroke_fill=(0, 0, 0))

    # 3. Clean Bottom Signature + Creator Attribution (avoids top-right collisions & fake placeholders)
    draw.text((w // 2, 1535), handle, font=_get_font(34, bold=True), fill=(255, 255, 255, 235), anchor="mm", stroke_width=4, stroke_fill=(0, 0, 0))
    generic_names = {"creator", "instagram creator", "tiktok creator", "youtube creator", "facebook creator", "social creator", "@editor"}
    clean_raw = (creator or "").strip()
    if clean_raw and clean_raw.lower() not in generic_names:
        clean_cr = clean_raw if clean_raw.startswith("@") else f"@{clean_raw}"
        draw.text((w // 2, 1585), f"Edit Credit: {clean_cr}", font=_get_font(26, bold=False), fill=(225, 230, 240, 215), anchor="mm", stroke_width=3, stroke_fill=(0, 0, 0))

    im.save(out_png, "PNG")
    return out_png


def render_song_edit_ranking(
    banner_title: str,
    clips: List[dict],
    output_mp4: Path,
    handle: str = "@OtakuSnapster",
    clip_dur: float = 8.5,
) -> Path:
    """
    Renders the complete Song Edit Ranking Short:
    - Plays ranked edits from #3 -> #2 -> #1 (or #N down to #1).
    - ZERO VOICEOVER. Original music track is extracted or mixed continuously across all clips.
    - Each clip gets 16:9 uncropped blur composition with synchronized HUD.
    """
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    output_mp4.parent.mkdir(parents=True, exist_ok=True)

    total = len(clips)
    play_order = list(range(total, 0, -1)) # E.g. #3 -> #2 -> #1

    segment_paths = []
    for rank in play_order:
        clip = clips[rank - 1]
        src = Path(clip["local_path"])
        views = int(clip.get("views") or 0)
        creator = clip.get("creator") or "@Editor"

        ov_png = TEMP_DIR / f"song_ov_rank_{rank}.png"
        create_song_ranking_overlay(banner_title, rank, total, views, creator, ov_png, handle=handle)

        seg_mp4 = TEMP_DIR / f"song_seg_{rank}.mp4"

        # Clip Duration & Earshot Beat-Synced Cut resolution (zero mid-word / mid-beat chops)
        src_dur = float(clip.get("duration") or clip_dur)
        ai_cut = clip.get("optimal_cut") or {}
        target_d = clip_dur if clip_dur > 0 else min(11.0, src_dur)
        earshot_used = False
        try:
            from audio_earshot import find_beat_synced_cut
            e_ss, e_ee, e_why = find_beat_synced_cut(src, target_dur=target_d, min_dur=5.5, max_dur=max(target_d + 2.0, 11.0))
            if e_ee > e_ss + 4.5:
                ss, dur = e_ss, e_ee - e_ss
                earshot_used = True
                logger.info(f"  🎧 [Earshot Song Cut #{rank}] {ss:.2f}s -> {e_ee:.2f}s ({e_why})")
        except Exception:
            pass
        if not earshot_used:
            if ai_cut.get("end_sec") and float(ai_cut.get("end_sec")) > float(ai_cut.get("start_sec", 0.0)) + 3.0:
                ss = max(0.0, float(ai_cut.get("start_sec", 0.0)))
                ai_dur = float(ai_cut["end_sec"]) - ss
                dur = min(clip_dur, ai_dur) if clip_dur > 0 else ai_dur
            else:
                dur = clip_dur if clip_dur > 0 else src_dur
                dur = min(dur, src_dur)
                ss = 0.0
                if src_dur > dur + 2.0:
                    ss = min(max(1.0, src_dur * 0.18), src_dur - dur - 0.5)

        try:
            from dsp_renderer import _detect_black_bar_crop, _safe_start_offset, _is_vertical_clip
            if ss < 0.8 and dur > 6.0:
                safe_ss = _safe_start_offset(src, src_dur, dur - 1.0)
                if safe_ss > ss:
                    dur = max(4.0, dur - (safe_ss - ss))
                    ss = safe_ss
            bar_crop = _detect_black_bar_crop(src, ss + min(2.5, dur * 0.35))
            is_vert = _is_vertical_clip(src) and not bar_crop
        except Exception:
            bar_crop = ""
            is_vert = False

        if is_vert:
            # True 9:16 full-bleed for vertical song edits
            vf = (
                f"[0:v]trim=0:{dur:.3f},setpts=(PTS-STARTPTS)/1.03,fps=30,"
                f"crop=trunc(iw*0.97/2)*2:trunc(ih*0.97/2)*2,"
                f"scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
                f"eq=contrast=1.08:saturation=1.14[comp];"
                f"[comp][1:v]overlay=0:0,format=yuv420p[vout]"
            )
        else:
            # Dual-layer blurred vertical canvas (scales 9:16 up to 1080x1440 and 16:9 crisply)
            vf = (
                f"[0:v]trim=0:{dur:.3f},setpts=(PTS-STARTPTS)/1.03,fps=30,{bar_crop}split=2[bg0][fg0];"
                f"[bg0]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,gblur=sigma=24,eq=brightness=-0.16[bg];"
                f"[fg0]crop=trunc(iw*0.97/2)*2:trunc(ih*0.97/2)*2,scale=1080:1440:force_original_aspect_ratio=decrease,scale=trunc(iw/2)*2:trunc(ih/2)*2,eq=contrast=1.08:saturation=1.14[fg];"
                f"[bg][fg]overlay=(W-w)/2:(H-h)/2[comp];"
                f"[comp][1:v]overlay=0:0,format=yuv420p[vout]"
            )

        # Forensic 48kHz +3% Anti-CID shield + smooth fade transitions + -14.0 LUFS
        out_dur = dur / 1.03
        fade_out_st = max(0.2, out_dur - 0.20)
        try:
            from dsp_renderer import _has_audio_stream
            has_aud = _has_audio_stream(src)
        except Exception:
            has_aud = True

        if has_aud:
            af_cmd = (
                f"[0:a]aresample=48000,highpass=f=80,asetrate=48000*1.03,atempo=1.0,aresample=48000,"
                f"aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
                f"atrim=0:{out_dur:.3f},asetpts=PTS-STARTPTS,"
                f"afade=t=in:st=0:d=0.12,afade=t=out:st={fade_out_st:.3f}:d=0.18,"
                f"loudnorm=I=-14.0:TP=-1.5:LRA=7.0,aresample=48000[aout]"
            )
            cmd = [
                FFMPEG, "-y",
                "-ss", f"{ss:.2f}", "-i", str(src),
                "-i", str(ov_png),
                "-filter_complex", f"{vf};{af_cmd}",
                "-map", "[vout]", "-map", "[aout]",
                "-t", f"{out_dur:.3f}",
                *_get_video_encoder_flags(), "-r", "30",
                "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                str(seg_mp4),
            ]
        else:
            cmd = [
                FFMPEG, "-y",
                "-ss", f"{ss:.2f}", "-i", str(src),
                "-i", str(ov_png),
                "-f", "lavfi", "-t", f"{out_dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo",
                "-filter_complex", vf,
                "-map", "[vout]", "-map", "2:a",
                "-t", f"{out_dur:.3f}",
                *_get_video_encoder_flags(), "-r", "30",
                "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                str(seg_mp4),
            ]
        subprocess.run(cmd, capture_output=True, check=True, timeout=120)
        segment_paths.append(seg_mp4)

    # Concat segments into final master
    concat_txt = TEMP_DIR / "song_concat.txt"
    lines = [f"file '{p.resolve().as_posix()}'" for p in segment_paths]
    concat_txt.write_text("\n".join(lines), encoding="utf-8")

    cmd_concat = [
        FFMPEG, "-y",
        "-f", "concat", "-safe", "0", "-i", str(concat_txt),
        "-c", "copy",
        str(output_mp4),
    ]
    subprocess.run(cmd_concat, capture_output=True, check=True, timeout=120)
    return output_mp4
