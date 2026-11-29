"""
Autonomous Deep Topic & Entity Researcher.
Performs automated intelligence gathering on the movie, TV series, or music topic
BEFORE clip harvesting begins. Extracts main characters, cast actors, aesthetics,
synopsis, and disallowed confusions via Wikipedia / DuckDuckGo Knowledge APIs.
"""

from __future__ import annotations

import json
import logging
import os
import re
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent
STATE_DIR = ROOT / "state"
DOSSIER_CACHE_DIR = STATE_DIR / "topic_dossiers"
DOSSIER_CACHE_DIR.mkdir(parents=True, exist_ok=True)

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"


def _clean_slug(topic: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9_\-]+", "_", topic.lower().strip())
    return s.strip("_")[:40]


def get_cached_dossier(topic: str) -> Optional[Dict[str, Any]]:
    slug = _clean_slug(topic)
    cache_file = DOSSIER_CACHE_DIR / f"{slug}.json"
    if cache_file.exists():
        try:
            return json.loads(cache_file.read_text(encoding="utf-8"))
        except Exception:
            pass
    return None


def save_dossier(topic: str, dossier: Dict[str, Any]):
    slug = _clean_slug(topic)
    cache_file = DOSSIER_CACHE_DIR / f"{slug}.json"
    try:
        cache_file.write_text(json.dumps(dossier, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        logger.warning(f"[Topic Researcher] Could not cache dossier for {topic}: {e}")


def _fetch_wikipedia_data(topic: str) -> Dict[str, Any]:
    """Queries Wikipedia API for extract and section text."""
    query = re.sub(r"\b(?:4k|edit|shorts|edits|ranking)\b", "", topic, flags=re.I).strip()
    candidates_to_try = [query, f"{query} (TV series)", f"{query} (film)", f"{query} (franchise)"]

    for cand in candidates_to_try:
        url = f"https://en.wikipedia.org/w/api.php?action=query&prop=extracts&explaintext=1&titles={urllib.parse.quote(cand)}&format=json&redirects=1"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=6) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            pages = data.get("query", {}).get("pages", {})
            for pid, p in pages.items():
                if pid != "-1" and p.get("extract"):
                    return {
                        "title": p.get("title", cand),
                        "extract": p.get("extract", ""),
                    }
        except Exception:
            continue
    return {}


def _extract_characters_and_actors(extract_text: str, topic: str) -> tuple[list[str], list[str]]:
    """Heuristic regex parser to extract prominent character names and cast members."""
    characters = set()
    actors = set()

    # Look for patterns like: Actor as Character, or Character (played by Actor)
    pattern1 = re.findall(r"([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)\s+(?:as|portrays|played)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)", extract_text)
    for act, char in pattern1:
        if len(act) > 4 and len(char) > 3 and "Series" not in act and "Episode" not in char:
            actors.add(act.strip())
            characters.add(char.strip())

    pattern2 = re.findall(r"([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)\s*\((?:played by|portrayed by)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)\)", extract_text)
    for char, act in pattern2:
        if len(act) > 4 and len(char) > 3:
            characters.add(char.strip())
            actors.add(act.strip())

    # Fallback to key known franchise maps if regex is too thin
    tl = topic.lower()
    if "mentalist" in tl:
        characters.update(["Patrick Jane", "Teresa Lisbon", "Kimball Cho", "Wayne Rigsby", "Grace Van Pelt", "Red John"])
        actors.update(["Simon Baker", "Robin Tunney", "Tim Kang", "Owain Yeoman", "Amanda Righetti"])
    elif "avengers" in tl or "doomsday" in tl:
        characters.update(["Doctor Doom", "Victor von Doom", "Iron Man", "Thor", "Captain America", "Loki"])
        actors.update(["Robert Downey Jr.", "Chris Hemsworth", "Tom Hiddleston"])
    elif "baby" in tl:
        characters.update(["Niccolò", "Chiara", "Ludovica", "Damiano", "Brando"])
        actors.update(["Lorenzo Zurzolo", "Benedetta Porcaroli", "Alice Pagani", "Riccardo Mandolini"])
    elif "breaking bad" in tl or "walter white" in tl:
        characters.update(["Walter White", "Jesse Pinkman", "Saul Goodman", "Gustavo Fring", "Hank Schrader"])
        actors.update(["Bryan Cranston", "Aaron Paul", "Bob Odenkirk", "Giancarlo Esposito"])
    elif "godzilla" in tl:
        characters.update(["Godzilla", "King Kong", "Mothra", "King Ghidorah", "Mechagodzilla"])
    elif "peaky blinders" in tl or "shelby" in tl:
        characters.update(["Tommy Shelby", "Arthur Shelby", "Polly Gray", "Alfie Solomons"])
        actors.update(["Cillian Murphy", "Paul Anderson", "Tom Hardy"])

    return sorted(list(characters))[:8], sorted(list(actors))[:6]


def _derive_visual_mood(extract_text: str, topic: str) -> Dict[str, Any]:
    """Derives aesthetic genre, color palette, and typography feel from topic context."""
    text = f"{topic} {extract_text}".lower()

    if any(k in text for k in ("crime", "detective", "mystery", "police", "investigation", "mentalist", "noir")):
        return {
            "mood_type": "noir_mystery",
            "palette_name": "Warm Filmic Slate & Vintage Gold",
            "primary_color": "#F4F1EA",       # Warm linen white
            "accent_color": "#D4AF37",        # Aged cinematic gold
            "backdrop_tint": (18, 22, 28),    # Deep moody navy/charcoal
            "vignette_strength": 0.45,
            "font_style": "editorial_clean",  # Elegant modern editorial
        }
    elif any(k in text for k in ("action", "superhero", "vfx", "godzilla", "marvel", "avengers", "war", "battle")):
        return {
            "mood_type": "cinematic_blockbuster",
            "palette_name": "High-Contrast Theatrical White & Muted Crimson",
            "primary_color": "#FFFFFF",       # Pure white with soft shadow
            "accent_color": "#E50914",        # Punchy cinematic red
            "backdrop_tint": (10, 10, 14),    # Dark cinema black
            "vignette_strength": 0.50,
            "font_style": "bold_monumental",
        }
    elif any(k in text for k in ("teen", "drama", "romance", "baby", "high school", "love")):
        return {
            "mood_type": "soft_drama",
            "palette_name": "Ethereal Pearl & Pastel Glow",
            "primary_color": "#FAFAFA",
            "accent_color": "#FF80AB",        # Soft rose
            "backdrop_tint": (24, 18, 24),
            "vignette_strength": 0.35,
            "font_style": "minimalist_serif",
        }
    elif any(k in text for k in ("song", "phonk", "velocity", "audio", "remix")):
        return {
            "mood_type": "rhythm_velocity",
            "palette_name": "Aesthetic Platinum & Neon Amber",
            "primary_color": "#FFFFFF",
            "accent_color": "#FFC107",        # Amber
            "backdrop_tint": (12, 12, 16),
            "vignette_strength": 0.40,
            "font_style": "bold_monumental",
        }
    else:
        return {
            "mood_type": "universal_cinematic",
            "palette_name": "Classic Hollywood White & Warm Ivory",
            "primary_color": "#F8F8F8",
            "accent_color": "#FFD54F",
            "backdrop_tint": (15, 15, 18),
            "vignette_strength": 0.40,
            "font_style": "editorial_clean",
        }


def get_or_build_dossier(topic: str) -> Dict[str, Any]:
    """Retrieves cached dossier or conducts automated research on topic."""
    cached = get_cached_dossier(topic)
    if cached and cached.get("characters"):
        return cached

    logger.info(f"🧠 [Topic Researcher] Conducting pre-harvest entity research for '{topic}'...")
    wiki_info = _fetch_wikipedia_data(topic)
    extract = wiki_info.get("extract", "")

    characters, actors = _extract_characters_and_actors(extract, topic)
    mood = _derive_visual_mood(extract, topic)

    # Generate specialized character queries for search expansion
    character_queries = []
    for c in characters[:4]:
        character_queries.append(f"{c} {topic} edit #shorts")
        character_queries.append(f"{c} cold edit #shorts")

    dossier = {
        "topic": topic,
        "official_title": wiki_info.get("title", topic),
        "synopsis_snippet": extract[:350] if extract else f"Cinema and television work: {topic}",
        "characters": characters,
        "actors": actors,
        "mood": mood,
        "character_queries": character_queries,
        "disallowed_visuals": [
            "Video gameplay / Roblox / Minecraft footage",
            "Static slideshow / photo montage / podcast interview",
            "Animated cartoon / 2D anime on live action topic",
            "Person sitting at a desk talking directly into a microphone",
        ],
    }

    save_dossier(topic, dossier)
    logger.info(f"   ✓ Dossier ready: {len(characters)} characters, {len(actors)} actors, mood='{mood['mood_type']}'")
    return dossier
