"""Pure FFmpeg + Pillow 1080x1920 renderer (zero voiceover) with 4-layer Anti-CID shield."""

import math
import os
import struct
import subprocess
import textwrap
import wave
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
BGM_DIR = ROOT / "assets" / "bgm"
TEMP_DIR = ROOT / "temp"
LOGO_PATH = ROOT / "otakulogo.jpg"

FFMPEG = r"C:\ffmpeg-7.1.1-full_build\bin\ffmpeg.exe" if os.path.exists(r"C:\ffmpeg-7.1.1-full_build\bin\ffmpeg.exe") else "ffmpeg"


def _font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    bundled_anton = str(ROOT / "assets" / "fonts" / "Anton-Regular.ttf")
    candidates = (
        [
            bundled_anton,
            "C:/Windows/Fonts/impact.ttf", "C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/segoeuib.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        ]
        if bold
        else [
            bundled_anton,
            "C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        ]
    )
    for fp in candidates:
        if os.path.exists(fp):
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                pass
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


GENRE_BGM_MAP = {
    "action_thriller": ["phonk_aggressive", "trending_rock", "trending_phonk"],
    "crime_mafia": ["dark_cinematic_tension", "trending_rock", "phonk_brazil_slowed"],
    "drama_prestige": ["dark_cinematic_tension", "epic_orchestral_strings", "trending_ambient"],
    "romance_teen_drama": ["trending_ambient", "synthwave_retrowave"],
    "horror_mystery": ["dark_cinematic_tension", "trending_ambient"],
    "fantasy_mythology": ["epic_orchestral_strings", "dark_cinematic_tension"],
    "war_historical": ["epic_orchestral_strings", "trending_rock"],
    "sports_underdog": ["trending_rock", "phonk_aggressive"],
    "comedy_sitcom": ["synthwave_retrowave", "trending_ambient"],
    "animated_cinema": ["synthwave_retrowave", "epic_orchestral_strings", "phonk_brazil_slowed"],
    "superhero_scifi": ["epic_orchestral_strings", "synthwave_retrowave", "phonk_aggressive"],
    "world_indian_cinema": ["phonk_aggressive", "trending_rock", "dark_cinematic_tension"],
}


def ensure_royalty_free_bgm(style: str = "auto", genre: str = "action_thriller", allow_network: bool = True) -> Path:
    """Auto-rotates across distinct genre-appropriate trending no-copyright BGM tracks to eliminate repetitive songs."""
    BGM_DIR.mkdir(parents=True, exist_ok=True)
    import random
    available_tracks = [
        f for ext in ("*.mp3", "*.wav") for f in BGM_DIR.glob(ext)
        if not f.stem.startswith("synth_") and f.stat().st_size > 100_000
    ]
    if available_tracks:
        # 1. If explicit style specified (e.g. 'rock', 'ambient', 'phonk')
        if style != "auto":
            matched = [f for f in available_tracks if style in f.stem.lower()]
            if matched:
                return random.choice(matched)

        # 2. Match based on genre mapping
        preferred_stems = GENRE_BGM_MAP.get(genre, ["trending_phonk", "trending_ambient", "trending_rock"])
        genre_matched = [f for f in available_tracks if any(pref in f.stem.lower() for pref in preferred_stems)]
        if genre_matched:
            return random.choice(genre_matched)

        return random.choice(available_tracks)

    # 2. Fetch real trending no-copyright BGM dynamically
    if allow_network:
        try:
            from clip_harvester import fetch_trending_bgm
            fetched = fetch_trending_bgm(style=style, out_dir=BGM_DIR)
            if fetched and fetched.exists():
                return fetched
        except Exception:
            pass

    out = BGM_DIR / f"synth_{style}.wav"
    if out.exists() and out.stat().st_size > 30_000:
        return out

    # Procedural original 48kHz stereo WAV stems via stdlib wave (100% copyright-free, zero lavfi quoting bugs)
    sr, dur_s = 48000, 30
    total = sr * dur_s
    buf = bytearray(total * 4)
    for i in range(total):
        t = i / sr
        if style == "phonk":
            v = (
                0.32 * math.sin(2 * math.pi * 55.0 * t) * math.exp(-5.0 * (t % 0.5))
                + 0.16 * math.sin(2 * math.pi * 110.0 * t) * math.exp(-9.0 * (t % 0.25))
                + 0.08 * math.sin(2 * math.pi * 220.0 * t) * (0.5 + 0.5 * math.sin(2 * math.pi * 2.0 * t))
            )
        elif style == "rock":
            v = (
                0.26 * math.sin(2 * math.pi * 82.4 * t) * math.exp(-3.5 * (t % 0.375))
                + 0.18 * math.sin(2 * math.pi * 123.5 * t) * math.exp(-6.0 * (t % 0.75))
                + 0.07 * math.sin(2 * math.pi * 329.6 * t)
            )
        else:
            v = (
                0.20 * math.sin(2 * math.pi * 130.8 * t)
                + 0.14 * math.sin(2 * math.pi * 196.0 * t)
                + 0.10 * math.sin(2 * math.pi * 246.9 * t) * (0.5 + 0.5 * math.sin(2 * math.pi * 0.25 * t))
            )
        sample = max(-32767, min(32767, int(v * 26000)))
        struct.pack_into("<hh", buf, i * 4, sample, sample)

    with wave.open(str(out), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(buf)
    return out


def _draw_outlined_text(draw: ImageDraw.ImageDraw, pos: tuple[int, int], text: str, font, fill, stroke: int = 5, anchor: str = "mm"):
    draw.text(pos, text, font=font, fill=fill, anchor=anchor, stroke_width=stroke, stroke_fill=(0, 0, 0))


def _draw_brand_and_credit(img: Image.Image, draw: ImageDraw.ImageDraw, handle: str, y_brand: int, editor_credit: str = ""):
    """Pastes circular otakulogo.jpg + @OtakuSnapster badge, plus visible on-screen editor credit."""
    f_brand = _font(36, bold=True)
    bbox = draw.textbbox((0, 0), handle, font=f_brand)
    text_w = bbox[2] - bbox[0]
    logo_sz = 64
    gap = 14

    if LOGO_PATH.exists():
        total_w = logo_sz + gap + text_w
        x0 = int((1080 - total_w) / 2)
        try:
            logo = Image.open(LOGO_PATH).convert("RGBA").resize((logo_sz, logo_sz), Image.Resampling.LANCZOS)
            mask = Image.new("L", (logo_sz, logo_sz), 0)
            ImageDraw.Draw(mask).ellipse([0, 0, logo_sz - 1, logo_sz - 1], fill=255)
            img.paste(logo, (x0, int(y_brand - logo_sz / 2)), mask)
            draw.ellipse([x0 - 2, int(y_brand - logo_sz / 2) - 2, x0 + logo_sz + 1, int(y_brand + logo_sz / 2) + 1], outline=(235, 185, 70, 220), width=3)
            _draw_outlined_text(draw, (x0 + logo_sz + gap, y_brand), handle, f_brand, (255, 255, 255, 230), stroke=3, anchor="lm")
        except Exception:
            _draw_outlined_text(draw, (540, y_brand), handle, f_brand, (255, 255, 255, 230), stroke=3)
    else:
        _draw_outlined_text(draw, (540, y_brand), handle, f_brand, (255, 255, 255, 230), stroke=3)

    generic_names = {"creator", "instagram creator", "tiktok creator", "youtube creator", "facebook creator", "social creator"}
    if editor_credit and editor_credit.strip().lower() not in generic_names:
        clean_ed = editor_credit.strip()[:28]
        _draw_outlined_text(draw, (540, y_brand + 56), f"Edit Credit: {clean_ed}", _font(28, bold=False), (225, 230, 240, 215), stroke=3)


def _make_ranking_overlay(
    topic: str,
    rank: int,
    total: int,
    labels: list[str],
    handle: str,
    out_png: Path,
    editor_credit: str = "",
    revealed_ranks: set[int] | None = None,
    mood_cfg: dict | None = None,
) -> Path:
    """
    Organic Film Editorial Layout:
    Replaces tech-savvy/neon clutter with film-matched typography, elegant organic tracking,
    and a minimalist aesthetic rank counter matching the reference style (e.g. Kimball Cho / Mentalist).
    """
    img = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Resolve palette from topic research mood or defaults
    mood = mood_cfg or {}
    primary_col = mood.get("primary_color", "#FFFFFF")
    accent_col = mood.get("accent_color", "#E5A93C")  # Warm cinematic amber/gold

    def _hex_to_rgb(hex_str: str, alpha: int = 255) -> tuple:
        h = hex_str.lstrip("#")
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), alpha)

    col_primary = _hex_to_rgb(primary_col)
    col_accent = _hex_to_rgb(accent_col)

    # 1. Elegant Film Header: Minimalist, clean tracking, zero boxy pills
    f_title = _font(64, bold=True)
    f_sub = _font(42, bold=False)

    short_topic = topic.strip()[:24].upper()
    _draw_outlined_text(draw, (540, 120), short_topic, f_title, col_primary, stroke=5)
    _draw_outlined_text(draw, (540, 185), "BEST MOMENTS RANKED", f_sub, col_accent, stroke=4)

    # 2. Minimalist Organic Rank Indicator (Upper Left)
    # Instead of robotic multi-color ladders, uses clean filmic rank: e.g. "01 / 03 • CHO DEADPAN"
    f_rank_num = _font(54, bold=True)
    f_rank_lbl = _font(38, bold=True)

    curr_label = labels[rank - 1][:24].upper() if rank - 1 < len(labels) else ""
    rank_str = f"0{rank}" if rank < 10 else f"{rank}"
    total_str = f"0{total}" if total < 10 else f"{total}"

    # Draw minimalist rank counter in safe zone
    _draw_outlined_text(draw, (70, 275), f"{rank_str}", f_rank_num, col_accent, stroke=4, anchor="lm")
    _draw_outlined_text(draw, (145, 277), f"/ {total_str}", _font(34, bold=False), (200, 200, 200, 220), stroke=3, anchor="lm")
    if curr_label:
        _draw_outlined_text(draw, (230, 277), f"•  {curr_label}", f_rank_lbl, col_primary, stroke=4, anchor="lm")

    # 3. Channel signature + Editor Credit cleanly at bottom
    _draw_brand_and_credit(img, draw, handle, y_brand=1520, editor_credit=editor_credit)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png)
    return out_png


def _make_banner_overlay(headline: str, bottom_label: str, handle: str, out_png: Path, dark_mode: bool = False, impact_emoji: str = "", editor_credit: str = "") -> Path:
    """Top white meme/hype bar (Refs #1, #2, #3, #11) OR black letterbox trivia header (Ref #4)."""
    img = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    wrapped = textwrap.wrap(headline.upper() if not dark_mode else headline, width=26)[:2]
    if dark_mode:
        f_h = _font(58, bold=True)
        for i, line in enumerate(wrapped):
            _draw_outlined_text(draw, (540, 420 + i * 70), line, f_h, (255, 255, 255), stroke=4)
        if bottom_label:
            _draw_outlined_text(draw, (540, 1345), bottom_label, _font(44, bold=False), (235, 235, 235), stroke=3)
    else:
        # Clean top white hook strip (Refs #1, #2, #11)
        draw.rectangle([0, 0, 1080, 320], fill=(250, 250, 250, 255))
        f_h = _font(56, bold=True)
        y_start = 155 if len(wrapped) == 1 else 120
        for i, line in enumerate(wrapped):
            draw.text((540, y_start + i * 74), line, font=f_h, fill=(18, 18, 18), anchor="mm")
        if bottom_label:
            for i, cline in enumerate(textwrap.wrap(bottom_label.upper(), width=34)[:2]):
                _draw_outlined_text(draw, (540, 1510 + i * 52), cline, _font(36, bold=True), (255, 235, 90), stroke=4)

    if impact_emoji:
        _draw_outlined_text(draw, (540, 960), impact_emoji, _font(110, bold=True), (255, 255, 255), stroke=6)

    _draw_brand_and_credit(img, draw, handle, y_brand=1760, editor_credit=editor_credit)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png)
    return out_png


def _has_audio_stream(video_path: Path) -> bool:
    proc = subprocess.run(
        [FFMPEG.replace("ffmpeg.exe", "ffprobe.exe") if FFMPEG.endswith("ffmpeg.exe") else "ffprobe",
         "-v", "error", "-select_streams", "a", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(video_path)],
        capture_output=True, text=True, timeout=15,
    )
    return "audio" in (proc.stdout or "")


def _detect_black_bar_crop(video_path: Path, ss: float) -> str:
    """Detects baked-in black letterbox/pillarbox bars and returns an ffmpeg crop=... filter or empty string."""
    try:
        proc = subprocess.run(
            [FFMPEG, "-hide_banner", "-ss", f"{ss + 1.0:.2f}", "-t", "2", "-i", str(video_path), "-vf", "cropdetect=24:16:0", "-f", "null", "-"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10,
        )
        import re as _re
        matches = _re.findall(r"crop=(\d+:\d+:\d+:\d+)", proc.stderr)
        if matches:
            w, h, x, y = map(int, matches[-1].split(":"))
            if w >= 240 and h >= 240:
                return f"crop={w}:{h}:{x}:{y},"
    except Exception:
        pass
    return ""


def _is_vertical_clip(video_path: Path) -> bool:
    """Returns True if source clip is already vertical (height > width) for true 9:16 full-bleed."""
    try:
        proc = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0:s=x", str(video_path)],
            capture_output=True, text=True, timeout=10,
        )
        w, h = [int(x) for x in proc.stdout.strip().split("x")[:2]]
        return h > w
    except Exception:
        return False


def _get_video_encoder_flags() -> list[str]:
    """Returns GPU-accelerated NVENC flags if available, else high-quality libx264."""
    use_gpu = os.environ.get("USE_GPU_NVENC", "0") in ("1", "true", "True")
    if use_gpu:
        try:
            res = subprocess.run([FFMPEG, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=5)
            if "h264_nvenc" in res.stdout:
                return ["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr", "-b:v", "12M", "-maxrate", "16M", "-bufsize", "24M"]
        except Exception:
            pass
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "19"]


def _safe_start_offset(video_path: Path, src_dur: float, target_dur: float) -> float:
    """Skips dark fade-in intros (>0.2s black frames at start) so renders pass 0-black-frame QA."""
    if src_dur <= target_dur + 2.5:
        return 0.0
    try:
        proc = subprocess.run(
            [FFMPEG, "-hide_banner", "-t", "5", "-i", str(video_path), "-vf", "blackdetect=d=0.15:pic_th=0.96", "-f", "null", "-"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15,
        )
        import re as _re
        m = _re.search(r"black_start:([0-9.]+)\s+black_end:([0-9.]+)", proc.stderr)
        if m and float(m.group(1)) < 0.8:
            return min(float(m.group(2)) + 0.25, src_dur - target_dur - 0.5)
    except Exception:
        pass
    return 1.2 if src_dur > target_dur + 3.0 else 0.0


def render_edit_ranking(
    topic: str,
    clips: list[dict],
    output_mp4: Path,
    handle: str = "@OtakuSnapster",
    clip_dur: float = 12.0,
    shuffled_order: bool = False,
    genre: str = "action_thriller",
    full_uncut: bool = False,
) -> Path:
    """Format 1 (Ref #9 / A5qnBoPq7t4): Dual-layer blurred BG + left ladder (countdown or shuffled 2->4->5->3->1) + 48kHz audio shield.
    Pass clip_dur<=0 or full_uncut=True to play every clip 100% full & uncut."""
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    bgm = ensure_royalty_free_bgm(style="auto", genre=genre)
    total = len(clips)
    # clips[0] is Rank #1 (highest views); standard plays #N->#1, shuffled plays #2->#4->#5->#3->#1 (Silenthaze retention hook)
    labels = [c.get("short_label") or f"Edit #{i}" for i, c in enumerate(clips, 1)]
    play_order = [r for r in (2, 4, 5, 3, 1) if r <= total] if (shuffled_order and total >= 4) else list(range(total, 0, -1))

    # Load topic research dossier if available to style overlays with authentic film mood
    mood_cfg = None
    try:
        from topic_researcher import get_cached_dossier
        dossier = get_cached_dossier(topic)
        if dossier:
            mood_cfg = dossier.get("mood")
    except Exception:
        pass

    segment_paths = []
    revealed: set[int] = set()
    for rank in play_order:
        revealed.add(rank)
        clip = clips[rank - 1]
        src = Path(clip["local_path"])
        ov = _make_ranking_overlay(
            topic, rank, total, labels, handle, TEMP_DIR / f"rank_ov_{rank}.png",
            editor_credit=clip.get("creator", ""),
            revealed_ranks=set(revealed),
            mood_cfg=mood_cfg,
        )
        seg = TEMP_DIR / f"rank_seg_{rank}.mp4"
        src_dur = float(clip.get("duration") or 30.0)
        ai_cut = clip.get("optimal_cut") or {}
        if full_uncut:
            # 100% complete uncut edit (e.g. Patrick Jane / The Mentalist): skip only pure black fade-in (<=1.2s)
            ss = min(_safe_start_offset(src, src_dur, max(1.0, src_dur - 1.5)), 1.2)
            dur = max(5.0, src_dur - ss)
        elif ai_cut.get("end_sec") and float(ai_cut.get("end_sec")) > float(ai_cut.get("start_sec", 0.0)) + 3.0:
            ss = max(0.0, float(ai_cut.get("start_sec", 0.0)))
            ai_dur = float(ai_cut["end_sec"]) - ss
            if ss < 0.8 and ai_dur > 8.0:
                safe_ss = _safe_start_offset(src, src_dur, ai_dur - 1.0)
                if safe_ss > ss:
                    ai_dur -= (safe_ss - ss)
                    ss = safe_ss
            dur = min(clip_dur, ai_dur) if clip_dur > 0 else ai_dur
        elif clip_dur <= 0:
            # Full uncut edit (skip pure black fade-in <=1.5s, trim trailing 2.5s outro logo/cards)
            ss = _safe_start_offset(src, src_dur, max(1.0, src_dur - 2.0))
            ss = min(ss, 1.5)
            # Cut trailing 2.5s where channel end cards / like-subscribe logos appear
            dur = max(5.0, src_dur - ss - (2.5 if src_dur >= 10.0 else 0.0))
        else:
            dur = min(clip_dur, max(5.0, src_dur - 1.0))
            ss = _safe_start_offset(src, src_dur, dur)

        # Two-stage 48kHz +4% pitch/tempo audio shield + 1.04x video speed/crop disrupts both Audio & Video CID
        has_aud = _has_audio_stream(src)
        if has_aud:
            # Preserve original clip audio 100% without background music clash
            aud_chain = (
                f"[0:a]aresample=48000,highpass=f=60,asetrate=48000*1.04,atempo=1.0,aresample=48000,"
                f"aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
                f"atrim=0:{dur/1.04:.3f},asetpts=PTS-STARTPTS,loudnorm=I=-14.0:TP=-1.5:LRA=7.0,aresample=48000[aout]"
            )
        else:
            # ONLY use BGM fallback when clip has NO audio stream
            aud_chain = (
                f"[2:a]atrim=0:{dur/1.04:.3f},asetpts=PTS-STARTPTS,"
                f"loudnorm=I=-14.0:TP=-1.5:LRA=7.0,aresample=48000,aformat=channel_layouts=stereo[aout]"
            )

        bar_crop = _detect_black_bar_crop(src, ss + min(3.0, dur * 0.35))
        if _is_vertical_clip(src) and not bar_crop:
            # True 9:16 full-bleed for vertical source edits (zero blurry sidebars)
            vf = (
                f"[0:v]trim=start=0:end={dur:.3f},setpts=(PTS-STARTPTS)/1.04,fps=30,"
                f"crop=trunc(iw*0.97/2)*2:trunc(ih*0.97/2)*2,"
                f"scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
                f"eq=contrast=1.08:saturation=1.12[comp];"
                f"[comp][1:v]overlay=0:0,format=yuv420p[vout]"
            )
        else:
            # Dual-layer blurred vertical canvas for 16:9 / 1:1 / letterboxed clips
            vf = (
                f"[0:v]trim=start=0:end={dur:.3f},setpts=(PTS-STARTPTS)/1.04,fps=30,{bar_crop}split=2[bg0][fg0];"
                f"[bg0]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,gblur=sigma=24,eq=brightness=-0.16[bg];"
                f"[fg0]crop=trunc(iw*0.96/2)*2:trunc(ih*0.96/2)*2,scale=1080:1920:force_original_aspect_ratio=decrease,scale=trunc(iw/2)*2:trunc(ih/2)*2,eq=contrast=1.08:saturation=1.12[fg];"
                f"[bg][fg]overlay=(W-w)/2:(H-h)/2[comp];"
                f"[comp][1:v]overlay=0:0,format=yuv420p[vout]"
            )
        cmd = [
            FFMPEG, "-y",
            "-ss", f"{ss:.2f}", "-i", str(src), "-i", str(ov), "-stream_loop", "-1", "-i", str(bgm),
            "-filter_complex", f"{vf};{aud_chain}",
            "-map", "[vout]", "-map", "[aout]",
            "-t", f"{dur/1.04:.3f}",
            *_get_video_encoder_flags(), "-r", "30",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            str(seg),
        ]
        subprocess.run(cmd, capture_output=True, check=True, timeout=240)
        segment_paths.append(seg)

    return _concat_segments(segment_paths, output_mp4)


def render_release_hype(
    headline: str,
    clips: list[dict],
    output_mp4: Path,
    handle: str = "@OtakuSnapster",
    shot_dur: float = 2.4,
    hook_clip: dict | None = None,
    genre: str = "fantasy_mythology",
) -> Path:
    """Format 2 (Ref #2 & #1/#3): Optional 3.2s IG/viral edit hook + rapid 2.4s hero cuts + trending no-CID phonk."""
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    bgm = ensure_royalty_free_bgm(style="auto", genre=genre)
    ov_hook = _make_banner_overlay("WAIT FOR THIS...", "WATCH TILL THE END", handle, TEMP_DIR / "hype_hook_ov.png", dark_mode=False)
    ov_normal = _make_banner_overlay(headline, "", handle, TEMP_DIR / "hype_ov.png", dark_mode=False)

    segs = []
    # Prepend 3.2s high-retention visual hook edit (from Instagram / assets/hooks / viral edit)
    if hook_clip and Path(hook_clip["local_path"]).exists():
        h_src = Path(hook_clip["local_path"])
        h_dur_src = float(hook_clip.get("duration") or 8.0)
        h_dur = min(3.2, max(2.2, h_dur_src - 0.5))
        h_ss = min(max(1.5, h_dur_src * 0.25), max(0.0, h_dur_src - h_dur - 0.3)) if h_dur_src > h_dur + 2.0 else 0.0
        h_seg = TEMP_DIR / "hype_hook_seg.mp4"
        vf_h = (
            f"[0:v]trim=0:{h_dur:.3f},setpts=PTS-STARTPTS,fps=30,"
            f"scale=1080:1600:force_original_aspect_ratio=increase,crop=1080:1600,"
            f"eq=contrast=1.16:saturation=1.25[vclip];"
            f"color=c=black:s=1080x1920:d={h_dur:.3f}:r=30[base];"
            f"[base][vclip]overlay=0:320[comp];"
            f"[comp][1:v]overlay=0:0,format=yuv420p[vout]"
        )
        subprocess.run(
            [
                FFMPEG, "-y", "-ss", f"{h_ss:.2f}", "-i", str(h_src), "-i", str(ov_hook),
                "-filter_complex", vf_h, "-map", "[vout]", "-an",
                "-t", f"{h_dur:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-r", "30",
                str(h_seg),
            ],
            capture_output=True, check=True, timeout=90,
        )
        segs.append(h_seg)

    for idx, clip in enumerate(clips):
        src = Path(clip["local_path"])
        seg = TEMP_DIR / f"hype_seg_{idx}.mp4"
        ov_clip = _make_banner_overlay(headline, "", handle, TEMP_DIR / f"hype_ov_{idx}.png", dark_mode=False, editor_credit=clip.get("creator", ""))
        src_dur = float(clip.get("duration") or shot_dur)
        dur = min(shot_dur, max(1.8, src_dur))
        # Skip studio intro logos (first 4-5s of promos/trailers) and land on hero action midpoint
        ss = min(max(4.5, src_dur * 0.48), max(0.0, src_dur - dur - 0.5)) if src_dur > dur + 5.0 else 0.0
        vf = (
            f"[0:v]trim=0:{dur:.3f},setpts=PTS-STARTPTS,fps=30,"
            f"scale=1080:1600:force_original_aspect_ratio=increase,crop=1080:1600,"
            f"eq=contrast=1.12:saturation=1.20[vclip];"
            f"color=c=black:s=1080x1920:d={dur:.3f}:r=30[base];"
            f"[base][vclip]overlay=0:320[comp];"
            f"[comp][1:v]overlay=0:0,format=yuv420p[vout]"
        )
        cmd = [
            FFMPEG, "-y",
            "-ss", f"{ss:.2f}", "-i", str(src), "-i", str(ov_clip),
            "-filter_complex", vf, "-map", "[vout]", "-an",
            "-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-r", "30",
            str(seg),
        ]
        subprocess.run(cmd, capture_output=True, check=True, timeout=90)
        segs.append(seg)

    silent_concat = TEMP_DIR / "hype_silent.mp4"
    _concat_segments(segs, silent_concat, has_audio=False)
    # Mux trending no-copyright phonk with +2% micro-pitch shield & -14 LUFS mastering
    subprocess.run(
        [
            FFMPEG, "-y", "-i", str(silent_concat), "-stream_loop", "-1", "-ss", "12", "-i", str(bgm),
            "-map", "0:v:0", "-map", "1:a:0", "-shortest",
            "-af", "aresample=48000,asetrate=48000*1.02,atempo=1/1.02,aresample=48000,loudnorm=I=-14.0:TP=-1.5:LRA=7.0,aformat=channel_layouts=stereo",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            str(output_mp4),
        ],
        capture_output=True, check=True, timeout=90,
    )
    return output_mp4


def render_movie_trivia_or_commentary(
    headline: str,
    clips: list[dict],
    output_mp4: Path,
    handle: str = "@OtakuSnapster",
    mode: str = "movie_trivia",
    genre: str = "action_thriller",
) -> Path:
    """Format 3: Ref #4 (black letterbox + 4.5s micro-clips + freeze fact) OR Ref #11 (commentary scene)."""
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    bgm = ensure_royalty_free_bgm(style="auto", genre=genre)
    dark_mode = mode == "movie_trivia"

    segs = []
    for idx, clip in enumerate(clips):
        src = Path(clip["local_path"])
        bottom = clip.get("fact_or_commentary") or clip.get("title", "")[:45]
        ov = _make_banner_overlay(headline, bottom, handle, TEMP_DIR / f"triv_ov_{idx}.png", dark_mode=dark_mode, editor_credit=clip.get("creator", ""))
        seg = TEMP_DIR / f"triv_seg_{idx}.mp4"
        src_dur = float(clip.get("duration") or 15.0)
        # Cut trailing 2.2s (creator/out-card/studio logos) so the clip ends cleanly on action dialogue
        usable_src_dur = max(5.0, src_dur - 2.2) if src_dur >= 8.0 else src_dur
        dur = 5.0 if dark_mode else min(usable_src_dur, max(15.0, usable_src_dur))

        # Skip leading black frames/dark fades
        ss = _safe_start_offset(src, src_dur, dur)

        has_aud = _has_audio_stream(src) and not dark_mode
        if has_aud:
            # Preserve original scene dialogue / audio cleanly without BGM clash
            aud = (
                f"[0:a]aresample=48000,highpass=f=60,asetrate=48000*1.03,atempo=1/1.03,aresample=48000,"
                f"aformat=channel_layouts=stereo,atrim=0:{dur:.3f},asetpts=PTS-STARTPTS,"
                f"loudnorm=I=-14.0:TP=-1.5:LRA=7.0,aresample=48000[aout]"
            )
        else:
            aud = (
                f"[2:a]atrim=0:{dur:.3f},asetpts=PTS-STARTPTS,"
                f"loudnorm=I=-14.0:TP=-1.5:LRA=7.0,aresample=48000,aformat=channel_layouts=stereo[aout]"
            )

        vf = (
            f"[0:v]trim=0:{dur:.3f},setpts=PTS-STARTPTS,fps=30,split=2[bg0][fg0];"
            f"[bg0]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,gblur=sigma=28,eq=brightness=-0.22[bg];"
            f"[fg0]scale=1080:1080:force_original_aspect_ratio=decrease,eq=contrast=1.08:saturation=1.14[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2[comp];"
            f"[comp][1:v]overlay=0:0,format=yuv420p[vout]"
        )
        subprocess.run(
            [
                FFMPEG, "-y", "-ss", f"{ss:.2f}", "-i", str(src), "-i", str(ov), "-stream_loop", "-1", "-i", str(bgm),
                "-filter_complex", f"{vf};{aud}", "-map", "[vout]", "-map", "[aout]",
                "-t", f"{dur:.3f}", *_get_video_encoder_flags(), "-r", "30",
                "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", str(seg),
            ],
            capture_output=True, check=True, timeout=120,
        )
        segs.append(seg)

    return _concat_segments(segs, output_mp4)


def _concat_segments(seg_paths: list[Path], out_mp4: Path, has_audio: bool = True) -> Path:
    list_file = TEMP_DIR / f"concat_{out_mp4.stem}.txt"
    lines = [f"file '{p.resolve().as_posix()}'" for p in seg_paths]
    list_file.write_text("\n".join(lines), encoding="utf-8")
    cmd = [FFMPEG, "-y", "-f", "concat", "-safe", "0", "-i", str(list_file), "-c", "copy", str(out_mp4)]
    if not has_audio:
        cmd = [FFMPEG, "-y", "-f", "concat", "-safe", "0", "-i", str(list_file), "-c:v", "copy", "-an", str(out_mp4)]
    subprocess.run(cmd, capture_output=True, check=True, timeout=60)
    return out_mp4
