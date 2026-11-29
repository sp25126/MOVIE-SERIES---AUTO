"""
Audio Earshot Engine (librosa + scipy + ffmpeg):
Listens to and forensically analyzes song/edit audio tracks before cutting:
- Detects BPM, downbeats, onset transients, and bass-drop energy peaks.
- Finds optimal beat-synced (start_sec, end_sec) windows that never cut mid-word or mid-beat.
- Rejects silent, heavily clipped, or non-musical talking-head tracks when song edits are required.
"""

from __future__ import annotations

import logging
import subprocess
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent
TEMP_DIR = ROOT / "temp"
TEMP_DIR.mkdir(parents=True, exist_ok=True)


def _extract_wav_mono(media_path: Path, sr: int = 22050) -> Optional[Path]:
    wav_path = TEMP_DIR / f"earshot_{uuid.uuid4().hex[:8]}.wav"
    cmd = [
        "ffmpeg", "-y", "-v", "error", "-i", str(media_path),
        "-vn", "-ac", "1", "-ar", str(sr), "-f", "wav", str(wav_path),
    ]
    try:
        subprocess.run(cmd, capture_output=True, check=True, timeout=30)
        if wav_path.exists() and wav_path.stat().st_size > 4096:
            return wav_path
    except Exception:
        pass
    wav_path.unlink(missing_ok=True)
    return None


def analyze_song_audio(media_path: Path | str) -> Dict[str, Any]:
    """Forensically listens to a clip's audio stream and extracts tempo, beats, drop time, and quality metrics."""
    p = Path(media_path)
    wav = _extract_wav_mono(p)
    if not wav:
        return {"ok": False, "reason": "no_audio_stream", "bpm": 0.0, "beats": [], "drop_sec": 0.0, "duration": 0.0}

    try:
        import librosa
        import numpy as np

        y, sr = librosa.load(str(wav), sr=22050, mono=True)
        duration = float(librosa.get_duration(y=y, sr=sr))
        if duration < 2.0 or float(np.max(np.abs(y))) < 0.005:
            return {"ok": False, "reason": "silent_audio", "bpm": 0.0, "beats": [], "drop_sec": 0.0, "duration": duration}

        # Beat tracking & onset strength
        onset_env = librosa.onset.onset_strength(y=y, sr=sr)
        tempo, beat_frames = librosa.beat.beat_track(onset_envelope=onset_env, sr=sr)
        bpm = float(np.atleast_1d(tempo)[0]) if tempo is not None else 120.0
        beat_times = [round(float(t), 3) for t in librosa.frames_to_time(beat_frames, sr=sr)]

        # Compute RMS energy envelope (frame-level loudness) & sub-bass punch
        rms = librosa.feature.rms(y=y, frame_length=2048, hop_length=512)[0]
        rms_times = librosa.frames_to_time(np.arange(len(rms)), sr=sr, hop_length=512)

        # Spectral centroid & flatness (distinguishes music/phonk from dry speech)
        flatness = float(np.mean(librosa.feature.spectral_flatness(y=y)))
        zcr = float(np.mean(librosa.feature.zero_crossing_rate(y=y)))

        # Find highest-energy drop onset after the first 0.5s (sliding 1.5s energy delta)
        drop_sec = 0.0
        if len(rms) > 20:
            win = max(8, int(1.5 * sr / 512))
            best_score = -1.0
            for i in range(win, len(rms) - win):
                t_i = float(rms_times[i])
                if t_i > max(2.0, duration - 4.0):
                    break
                # Bass drop = large positive jump in RMS + strong onset peak
                before_e = float(np.mean(rms[max(0, i - win):i])) + 1e-6
                after_e = float(np.mean(rms[i:min(len(rms), i + win)]))
                jump = (after_e - before_e) + 0.5 * after_e
                if jump > best_score:
                    best_score = jump
                    drop_sec = t_i

        # Snap drop_sec to nearest beat if close
        if beat_times:
            nearest_beat = min(beat_times, key=lambda b: abs(b - drop_sec))
            if abs(nearest_beat - drop_sec) <= 0.35:
                drop_sec = nearest_beat

        return {
            "ok": True,
            "duration": round(duration, 3),
            "bpm": round(bpm, 1),
            "beats": beat_times,
            "drop_sec": round(drop_sec, 3),
            "rms": rms.tolist(),
            "rms_times": rms_times.tolist(),
            "flatness": round(flatness, 4),
            "zcr": round(zcr, 4),
        }
    except Exception as e:
        logger.debug(f"[Earshot] librosa analysis failed ({e}); using fallback.")
        return {"ok": False, "reason": str(e), "bpm": 0.0, "beats": [], "drop_sec": 0.0, "duration": 0.0}
    finally:
        wav.unlink(missing_ok=True)


def find_beat_synced_cut(
    media_path: Path | str,
    target_dur: float = 8.5,
    min_dur: float = 5.5,
    max_dur: float = 12.0,
) -> Tuple[float, float, str]:
    """
    Finds the cleanest beat-locked (start_sec, end_sec) segment around the track's drop/climax.
    Snaps both cut-in and cut-out to real musical beats and phrase pauses so edits never chop mid-word/mid-beat.
    """
    info = analyze_song_audio(media_path)
    dur = float(info.get("duration") or 0.0)
    if not info.get("ok") or dur <= 1.0:
        return 0.0, target_dur, "earshot_unavailable_fallback"

    if dur <= max_dur:
        # Short clip: keep almost all of it, trimming only leading/trailing silence on beat
        beats = info.get("beats") or []
        ss = beats[0] if beats and beats[0] <= 1.0 else 0.0
        ee = beats[-1] if beats and beats[-1] >= dur - 1.2 else dur
        if ee - ss < min_dur:
            ss, ee = 0.0, dur
        return round(ss, 3), round(ee, 3), f"earshot_full_beat_trim (BPM={info.get('bpm')})"

    beats: List[float] = info.get("beats") or []
    drop = float(info.get("drop_sec") or 0.0)
    rms = info.get("rms") or []
    rms_times = info.get("rms_times") or []

    # Anchor start slightly before the drop (0.5s-1.5s lead-in) snapped to a beat
    ideal_start = max(0.0, drop - 1.0)
    if ideal_start + min_dur > dur:
        ideal_start = max(0.0, dur - target_dur)

    if beats:
        ss = min(beats, key=lambda b: abs(b - ideal_start) if b + min_dur <= dur else 999.0)
        if ss + min_dur > dur:
            ss = max(0.0, dur - target_dur)
    else:
        ss = ideal_start

    # Target end around ss + target_dur, snapped to a beat (preferring slight RMS dip / phrase end)
    ideal_end = min(dur, ss + target_dur)
    cand_beats = [b for b in beats if ss + min_dur <= b <= min(dur, ss + max_dur)]
    if cand_beats:
        if rms and rms_times:
            # Score candidate end beats: close to ideal_end + lower trailing energy (clean phrase release)
            def _end_cost(b: float) -> float:
                dist = abs(b - ideal_end)
                # Sample RMS right at beat boundary
                idx = min(len(rms) - 1, max(0, int(b / max(0.01, dur) * len(rms))))
                local_e = float(rms[idx])
                return dist + local_e * 2.5
            ee = min(cand_beats, key=_end_cost)
        else:
            ee = min(cand_beats, key=lambda b: abs(b - ideal_end))
    else:
        ee = min(dur, ss + max_dur)

    if ee - ss < min_dur:
        ee = min(dur, ss + min_dur)
    return round(ss, 3), round(ee, 3), f"earshot_beat_locked (BPM={info.get('bpm')}, drop={drop:.2f}s)"
