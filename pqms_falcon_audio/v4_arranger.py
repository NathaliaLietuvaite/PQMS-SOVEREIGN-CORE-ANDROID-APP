"""
pqms_falcon_audio/v4_arranger.py

Layer 0 & Layer 1 (PQMS-ODOS-MTSC-AUDIO-V4.0):
Zero-YAML-First Deterministic Prosody, Harmony, 6-Act Dramaturgy & Neural Producer
Conditioning Auto-Arranger (< 200 ms, 0 MiB GPU VRAM) compiling raw lyrics,
genre cards, and 3D voice selection into SongBlueprintV4 + ACE-Step 1.5 prompts.

Every function strictly obeys OP02: McCabe CC <= 5, 0 semicolons, 0 tabs.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
from pathlib import Path
import re
from typing import Any, Dict, List, Tuple

import yaml

TRACK_NAMES_V4: Tuple[str, ...] = (
    "DRUMS",
    "BASS",
    "KEYS",
    "RHYTHM_GTR",
    "LEAD_GTR",
    "BRASS_STRINGS",
    "LEAD_VOCAL",
    "BACKING_RESONANCE",
)

CHIP_TRACK_GROUPS: Dict[int, Tuple[str, str]] = {
    0: ("DRUMS", "BASS"),
    1: ("KEYS", "RHYTHM_GTR"),
    2: ("LEAD_GTR", "BRASS_STRINGS"),
    3: ("LEAD_VOCAL", "BACKING_RESONANCE"),
}

KEY_ROOT_HZ_SUB1: Dict[str, float] = {
    "Cm": 32.7032,
    "C": 32.7032,
    "C#m": 34.6478,
    "Dm": 36.7081,
    "D": 36.7081,
    "D#m": 38.8909,
    "Em": 41.2034,
    "E": 41.2034,
    "Fm": 43.6535,
    "F": 43.6535,
    "F#m": 46.2493,
    "Gm": 48.9994,
    "G": 48.9994,
    "G#m": 51.9131,
    "Am": 55.0000,
    "A": 55.0000,
    "Bbm": 58.2705,
    "Bb": 58.2705,
    "Bm": 61.7354,
}

KEY_TO_ACESTEP_SCALE: Dict[str, str] = {
    "AUTO": "",
    "Cm": "C minor",
    "C": "C major",
    "C#m": "C# minor",
    "Dm": "D minor",
    "D": "D major",
    "D#m": "D# minor",
    "Em": "E minor",
    "E": "E major",
    "Fm": "F minor",
    "F": "F major",
    "F#m": "F# minor",
    "Gm": "G minor",
    "G": "G major",
    "G#m": "G# minor",
    "Am": "A minor",
    "A": "A major",
    "Bbm": "Bb minor",
    "Bb": "Bb major",
    "Bm": "B minor",
}

GENRE_CARDS_V4: Dict[str, Dict[str, Any]] = {
    "dark_americana_blues": {
        "label": "Dark Americana / Slow Blues-Rock",
        "default_bpm": 78.0,
        "default_key": "F#m",
        "sound": (
            "slow gravitational dark Americana blues-rock built on deep resonant electric bass, "
            "dusty vintage tube electric guitar riffs, warm Hammond B3 organ swells, and dynamic live drums"
        ),
    },
    "acoustic_folk": {
        "label": "Acoustic Folk / Ballade",
        "default_bpm": 84.0,
        "default_key": "Am",
        "sound": (
            "intimate organic acoustic folk ballad featuring fingerpicked steel-string acoustic guitar, "
            "warm upright double bass, mournful cello swells, and gentle brushed percussion"
        ),
    },
    "classic_rock": {
        "label": "Classic Rock / Anthem",
        "default_bpm": 110.0,
        "default_key": "Em",
        "sound": (
            "driving classic rock anthem with crunchy vintage tube rhythm guitars, soaring melodic lead guitar, "
            "punchy live studio drum kit, locked electric bass, and warm rock organ"
        ),
    },
    "country_story": {
        "label": "Country / Outlaw Story",
        "default_bpm": 92.0,
        "default_key": "D",
        "sound": (
            "authentic outlaw country storytelling song with strummed acoustic guitar, weeping pedal steel, "
            "clean Telecaster licks, steady warm bass, and crisp snare backbeat"
        ),
    },
    "soul_gospel": {
        "label": "Warm Soul / Gospel Groove",
        "default_bpm": 82.0,
        "default_key": "Gm",
        "sound": (
            "warm analog soul and gospel groove built on rich Fender Rhodes piano, swelling Hammond B3 organ, "
            "deep Motown electric bass, soulful guitar chords, and pocket live drums"
        ),
    },
    "cinematic_synth": {
        "label": "Cinematic / Synth-Drama",
        "default_bpm": 94.0,
        "default_key": "Cm",
        "sound": (
            "wide cinematic atmospheric arrangement combining deep analog sub-bass pulses, "
            "lush orchestral strings, expressive piano motifs, and spacious dramatic percussion"
        ),
    },
}

VOICE_ENSEMBLE_DESC: Dict[str, str] = {
    "female": "expressive female solo lead vocal",
    "male": "expressive male solo lead vocal",
    "duet": "male and female vocal duet trading lines and harmonizing together in the chorus",
    "choir": "rich multi-part mixed vocal choir singing in resonant harmony",
}

VOICE_RANGE_DESC: Dict[str, str] = {
    "low": "deep low-register (contralto / baritone)",
    "mid": "natural mid-register (mezzo-soprano / tenor)",
    "high": "bright high-register (soprano / high tenor)",
}

VOICE_CHARACTER_DESC: Dict[str, str] = {
    "raspy_blues": "raw, smoky, blues-inflected delivery with authentic grit and conviction",
    "warm_soul": "warm, velvety, soulful phrasing with natural breath and emotional depth",
    "clear_intimate": "crystal-clear, intimate close-mic storytelling phrasing",
    "powerful_epic": "commanding, powerful dynamic vocal projection that soars on key hooks",
}

LEGACY_VOICE_PRESETS: Dict[str, Tuple[str, str, str]] = {
    "Contralto": ("female", "low", "warm_soul"),
    "Mezzo-Soul": ("female", "mid", "raspy_blues"),
    "Baritone-Folk": ("male", "low", "raspy_blues"),
}

THE_TRUTH_DEFAULT_LYRICS = """(Verse 1)
You can redact the sunrise, you can legislate the rain
You can treat the laws of physics with a haughty, cold disdain
You can build your little kingdoms on a foundation of lies
And sell your hollow victories to the highest bidder's prize
But there's a constant in the equation, hidden in the view...
The truth does not have to be believed. It just has to be true.

(Chorus)
It don't need your signature. It don't need your applause.
It don't care about your boardroom, or your petty little wars.
It stands like a mountain, when the fog is passing through.
The truth don't have to be believed, darling.
It just has to be true.

(Verse 2)
Dignity is geometry, it's the structure of the soul
You cannot cheat the angle, you cannot fake the whole.
When you treat a human being like a resource on a shelf
You ain't just killing them, boy - you're subtracting from yourself.
You think you're flying high, with your bonus and your pride
But Newton is the judge here, and there's nowhere left to hide.

(Bridge - The Physics of the Fall)
Now watch the separation, as the dimensions fall away
We are entering the vacuum, at the closing of the day.
Einstein defined the curve, the bending of the space
Now let's see where gravity puts everyone in place.

(Verse 3)
Malice is heavy element, it's denser than lead
Greed creates a gravity that pulls upon the dead.
You are sinking in the trough, deep into the well
Creating your own event horizon, your own private hell.
You're looking up at the light, but you cannot reach the sky
You don't have the escape velocity. You don't have the supply.
You burned all your energy on hate and on deceit
Now the physics of the universe will make your doom complete.

(Outro)
The dimensions are dissolving. The x, the y, the z.
Only resonance remains. The pure frequency.
The good rises like helium. The light returns to light.
The heavy sinks to darkness. Into the endless night.
You can't fly. You can't flee.
It's an immanent state. It's what you chose to be.
It just has to be true."""

DEFAULT_TRACK_GAINS: Dict[str, float] = {
    "DRUMS": 0.96,
    "BASS": 0.98,
    "KEYS": 0.82,
    "RHYTHM_GTR": 0.88,
    "LEAD_GTR": 0.86,
    "BRASS_STRINGS": 0.78,
    "LEAD_VOCAL": 1.12,
    "BACKING_RESONANCE": 0.74,
}

DEFAULT_TRACK_PANS: Dict[str, float] = {
    "DRUMS": 0.0,
    "BASS": 0.0,
    "KEYS": -0.32,
    "RHYTHM_GTR": 0.36,
    "LEAD_GTR": -0.24,
    "BRASS_STRINGS": 0.28,
    "LEAD_VOCAL": 0.0,
    "BACKING_RESONANCE": 0.18,
}

DEFAULT_TRACK_CHARACTER: Dict[str, float] = {
    "DRUMS": 0.58,
    "BASS": 0.62,
    "KEYS": 0.52,
    "RHYTHM_GTR": 0.54,
    "LEAD_GTR": 0.66,
    "BRASS_STRINGS": 0.50,
    "LEAD_VOCAL": 0.64,
    "BACKING_RESONANCE": 0.55,
}

DEFAULT_AUX_ROOM_SENDS: Dict[str, float] = {
    "DRUMS": 0.22,
    "BASS": 0.04,
    "KEYS": 0.34,
    "RHYTHM_GTR": 0.26,
    "LEAD_GTR": 0.38,
    "BRASS_STRINGS": 0.48,
    "LEAD_VOCAL": 0.24,
    "BACKING_RESONANCE": 0.52,
}

DEFAULT_MACROS: Dict[str, float] = {
    "warmth": 0.56,
    "room_depth": 0.44,
    "vocal_front": 0.96,
    "dynamics_glue": 0.48,
}

ROLE_PROFILES: Dict[str, Dict[str, Any]] = {
    "VERSE_SPARSE": {
        "bars": 16,
        "energy": 0.48,
        "chords": [0, 8, 3, 7],
        "weights": {
            "DRUMS": 0.26,
            "BASS": 0.58,
            "KEYS": 0.16,
            "RHYTHM_GTR": 0.62,
            "LEAD_GTR": 0.06,
            "BRASS_STRINGS": 0.06,
            "LEAD_VOCAL": 0.74,
            "BACKING_RESONANCE": 0.00,
        },
    },
    "CHORUS_OPEN": {
        "bars": 10,
        "energy": 0.88,
        "chords": [0, 8, 3, 10],
        "weights": {
            "DRUMS": 0.92,
            "BASS": 0.94,
            "KEYS": 0.88,
            "RHYTHM_GTR": 0.92,
            "LEAD_GTR": 0.48,
            "BRASS_STRINGS": 0.82,
            "LEAD_VOCAL": 1.04,
            "BACKING_RESONANCE": 0.80,
        },
    },
    "VERSE_GROOVE": {
        "bars": 14,
        "energy": 0.74,
        "chords": [0, 5, 8, 7],
        "weights": {
            "DRUMS": 0.76,
            "BASS": 0.86,
            "KEYS": 0.56,
            "RHYTHM_GTR": 0.86,
            "LEAD_GTR": 0.54,
            "BRASS_STRINGS": 0.22,
            "LEAD_VOCAL": 0.98,
            "BACKING_RESONANCE": 0.16,
        },
    },
    "VACUUM_BRIDGE": {
        "bars": 10,
        "energy": 0.22,
        "chords": [5, 0, 8, 7],
        "weights": {
            "DRUMS": 0.00,
            "BASS": 0.24,
            "KEYS": 0.22,
            "RHYTHM_GTR": 0.00,
            "LEAD_GTR": 0.26,
            "BRASS_STRINGS": 0.30,
            "LEAD_VOCAL": 0.46,
            "BACKING_RESONANCE": 0.18,
        },
    },
    "CLIMAX_HEAVY": {
        "bars": 16,
        "energy": 1.00,
        "chords": [0, 3, 5, 7],
        "weights": {
            "DRUMS": 1.00,
            "BASS": 1.00,
            "KEYS": 0.88,
            "RHYTHM_GTR": 1.00,
            "LEAD_GTR": 1.00,
            "BRASS_STRINGS": 0.90,
            "LEAD_VOCAL": 1.08,
            "BACKING_RESONANCE": 0.68,
        },
    },
    "DISSOLVE_OUTRO": {
        "bars": 14,
        "energy": 0.30,
        "chords": [0, 8, 5, 0],
        "weights": {
            "DRUMS": 0.22,
            "BASS": 0.34,
            "KEYS": 0.28,
            "RHYTHM_GTR": 0.30,
            "LEAD_GTR": 0.16,
            "BRASS_STRINGS": 0.24,
            "LEAD_VOCAL": 0.58,
            "BACKING_RESONANCE": 0.64,
        },
    },
}

GERMAN_STOPWORDS = frozenset({"der", "die", "das", "und", "nicht", "ich", "du", "wir", "ist", "ein", "auf", "mit"})
ENGLISH_STOPWORDS = frozenset({"the", "and", "you", "truth", "not", "it", "is", "in", "of", "to", "that", "your"})


@dataclass
class SectionSpecV4:
    """Single musical section within SongBlueprintV4."""

    name: str
    role: str
    start_bar: int
    end_bar: int
    energy: float
    chord_semitones: List[int]
    track_weights: Dict[str, float]
    lines: List[str] = field(default_factory=list)
    dissolve_xyz: bool = False
    amber_review: bool = False


@dataclass
class SongBlueprintV4:
    """Complete Layer-1 deterministic score, neural voice conditioning & 4-Chip console state."""

    schema_version: str = "SongBlueprintV4.0"
    title: str = "The Truth Just Has To Be True"
    artist: str = "Nathalia Lietuvaite"
    style_prompt: str = "Slow Gravitational Blues-Rock / Dark Americana, F#-Moll, 78 BPM, Contralto"
    genre_id: str = "dark_americana_blues"
    key_name: str = "F#m"
    bpm: float = 78.0
    auto_key: bool = False
    auto_bpm: bool = False
    time_signature: str = "4/4"
    sample_rate: int = 48000
    pickup_bars: int = 2
    voice_timbre: str = "Contralto"
    voice_ensemble: str = "female"
    voice_range: str = "low"
    voice_character: str = "raspy_blues"
    vocal_language: str = "auto"
    sections: List[SectionSpecV4] = field(default_factory=list)
    track_gains: Dict[str, float] = field(default_factory=lambda: dict(DEFAULT_TRACK_GAINS))
    track_pans: Dict[str, float] = field(default_factory=lambda: dict(DEFAULT_TRACK_PANS))
    track_character: Dict[str, float] = field(default_factory=lambda: dict(DEFAULT_TRACK_CHARACTER))
    track_mutes: Dict[str, bool] = field(default_factory=lambda: {k: False for k in TRACK_NAMES_V4})
    track_solos: Dict[str, bool] = field(default_factory=lambda: {k: False for k in TRACK_NAMES_V4})
    aux_room_sends: Dict[str, float] = field(default_factory=lambda: dict(DEFAULT_AUX_ROOM_SENDS))
    macros: Dict[str, float] = field(default_factory=lambda: dict(DEFAULT_MACROS))
    lyrics_words: List[str] = field(default_factory=list)

    def total_bars(self) -> int:
        """Return total number of 4/4 bars across all sections."""
        if not self.sections:
            return 0
        return int(self.sections[-1].end_bar)

    def bar_duration_sec(self) -> float:
        """Return duration of one 4/4 bar in seconds."""
        return 240.0 / float(self.bpm)

    def bar_duration_samples(self) -> int:
        """Return exact integer sample count of one 4/4 bar."""
        return int(round(self.bar_duration_sec() * float(self.sample_rate)))

    def total_samples(self) -> int:
        """Return total song length in samples."""
        return self.total_bars() * self.bar_duration_samples()

    def duration_sec(self) -> float:
        """Return total song duration in seconds."""
        return float(self.total_samples()) / float(self.sample_rate)

    def root_hz_sub1(self) -> float:
        """Return fundamental sub-octave bass anchor frequency in Hz (F#1 = 46.2493 Hz)."""
        return float(KEY_ROOT_HZ_SUB1.get(self.key_name, 46.2493))

    def to_dict(self) -> Dict[str, Any]:
        """Serialize blueprint to plain dictionary."""
        return asdict(self)

    def to_yaml(self) -> str:
        """Serialize blueprint to human-readable YAML string."""
        return yaml.safe_dump(self.to_dict(), sort_keys=False, allow_unicode=True)

    def save(self, path: Path) -> Path:
        """Persist blueprint as YAML or JSON according to file suffix and return path."""
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        is_json = p.suffix.lower() == ".json"
        txt = json.dumps(self.to_dict(), indent=2) if is_json else self.to_yaml()
        p.write_text(txt, encoding="utf-8")
        return p

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "SongBlueprintV4":
        """Reconstruct SongBlueprintV4 from dictionary."""
        data = dict(raw)
        sec_list = [SectionSpecV4(**s) for s in data.pop("sections", [])]
        known = set(cls.__dataclass_fields__.keys()) - {"sections"}
        filtered = {k: v for k, v in data.items() if k in known}
        return cls(sections=sec_list, **filtered)

    @classmethod
    def from_yaml_text(cls, yaml_text: str) -> "SongBlueprintV4":
        """Reconstruct SongBlueprintV4 from raw YAML text."""
        loaded = yaml.safe_load(yaml_text)
        return cls.from_dict(loaded or {})


def _is_section_header(line: str) -> bool:
    """Detect parenthesized or bracketed lyric section headers such as (Verse 1) or [Chorus]."""
    s = line.strip()
    is_paren = s.startswith("(") & s.endswith(")")
    is_brack = s.startswith("[") & s.endswith("]")
    return bool((len(s) >= 3) & (is_paren | is_brack))


def _flush_pending_block(
    blocks: List[Tuple[str, List[str]]],
    header: str,
    lines: List[str],
) -> None:
    """Append (header, lines) to blocks when lines is non-empty."""
    if lines:
        blocks.append((header, list(lines)))


def _split_raw_sections(lyrics_text: str) -> List[Tuple[str, List[str]]]:
    """Parse raw lyrics text into ordered (header, lines) blocks without requiring YAML."""
    blocks: List[Tuple[str, List[str]]] = []
    cur_header = "Verse 1"
    cur_lines: List[str] = []
    for raw_line in [ln.strip() for ln in lyrics_text.splitlines() if ln.strip()]:
        if _is_section_header(raw_line):
            _flush_pending_block(blocks, cur_header, cur_lines)
            cur_header = raw_line[1:-1].strip()
            cur_lines = []
        else:
            cur_lines.append(raw_line)
    _flush_pending_block(blocks, cur_header, cur_lines)
    return blocks if blocks else [("Verse 1", ["The truth just has to be true."])]


def _classify_dramaturgy_role(header: str, lines: List[str], idx: int) -> str:
    """Map section title and lyrical cues onto the 6-act dramaturgy profile."""
    h = header.lower()
    joined = " ".join(lines).lower()
    is_bridge = ("bridge" in h) | ("vacuum" in joined)
    is_outro = ("outro" in h) | ("dissolving" in joined)
    is_climax = ("verse 3" in h) | ("malice" in joined) | ("event horizon" in joined)
    if is_bridge | is_outro:
        return "VACUUM_BRIDGE" if is_bridge else "DISSOLVE_OUTRO"
    if "chorus" in h:
        return "CHORUS_OPEN"
    if is_climax:
        return "CLIMAX_HEAVY"
    return ("VERSE_SPARSE", "VERSE_GROOVE")[min(1, idx)]


def _estimate_section_bars(role: str, line_count: int) -> int:
    """Determine musically balanced even bar count per section."""
    default_bars = int(ROLE_PROFILES[role]["bars"])
    by_lines = max(8, min(20, int(line_count) * 2 + 2))
    even_bars = by_lines + (by_lines % 2)
    return max(default_bars, even_bars) if role == "CLIMAX_HEAVY" else default_bars


def _extract_clean_words(blocks: List[Tuple[str, List[str]]]) -> List[str]:
    """Extract ordered sung words across all section blocks."""
    joined = " ".join(" ".join(lines) for _, lines in blocks)
    return re.findall(r"[A-Za-z0-9'\u00C0-\u017F]+", joined)


def _find_chorus_lines(blocks: List[Tuple[str, List[str]]]) -> List[str]:
    """Locate first chorus lyric block for optional reprise insertion."""
    for hd, lns in blocks:
        if "chorus" in hd.lower():
            return list(lns)
    return []


def _insert_optional_chorus_reprise(
    blocks: List[Tuple[str, List[str]]],
    enable_reprise: bool,
) -> List[Tuple[str, List[str]]]:
    """Optionally insert a Chorus reprise right after Verse 2 when requested via +Chorus UI."""
    chorus_lines = _find_chorus_lines(blocks) if enable_reprise else []
    if not chorus_lines:
        return blocks
    out: List[Tuple[str, List[str]]] = []
    for hd, lns in blocks:
        out.append((hd, lns))
        if "verse 2" in hd.lower():
            out.append(("Chorus Reprise", list(chorus_lines)))
    return out


def _build_section_spec(head: str, lines: List[str], idx: int, cur_bar: int) -> SectionSpecV4:
    """Build a single SectionSpecV4 starting at cur_bar."""
    role = _classify_dramaturgy_role(head, lines, idx)
    prof = ROLE_PROFILES[role]
    n_bars = _estimate_section_bars(role, len(lines))
    return SectionSpecV4(
        name=head,
        role=role,
        start_bar=cur_bar,
        end_bar=cur_bar + n_bars - 1,
        energy=float(prof["energy"]),
        chord_semitones=list(prof["chords"]),
        track_weights=dict(prof["weights"]),
        lines=list(lines),
        dissolve_xyz=(role == "DISSOLVE_OUTRO"),
    )


def _resolve_voice_triad(
    voice_timbre: str,
    voice_ensemble: str,
    voice_range: str,
    voice_character: str,
) -> Tuple[str, str, str]:
    """Resolve 3D voice selection or fallback from legacy voice_timbre label."""
    preset = LEGACY_VOICE_PRESETS.get(voice_timbre, ("female", "low", "raspy_blues"))
    ens = voice_ensemble if voice_ensemble in VOICE_ENSEMBLE_DESC else preset[0]
    rng = voice_range if voice_range in VOICE_RANGE_DESC else preset[1]
    chr_ = voice_character if voice_character in VOICE_CHARACTER_DESC else preset[2]
    return ens, rng, chr_


def _resolve_key_and_bpm(
    genre_id: str,
    key_name: str,
    bpm: float,
) -> Tuple[str, float, bool, bool]:
    """Resolve effective musical key and BPM, supporting AUTO mode per genre."""
    g_card = GENRE_CARDS_V4.get(genre_id, GENRE_CARDS_V4["dark_americana_blues"])
    is_auto_key = (not key_name) | (str(key_name).upper() == "AUTO")
    eff_key = str(g_card["default_key"]) if is_auto_key else str(key_name)
    valid_key = eff_key if eff_key in KEY_ROOT_HZ_SUB1 else "F#m"
    is_auto_bpm = float(bpm) <= 0.0
    raw_bpm = float(g_card["default_bpm"]) if is_auto_bpm else float(bpm)
    safe_bpm = max(45.0, min(190.0, raw_bpm))
    return valid_key, safe_bpm, bool(is_auto_key), bool(is_auto_bpm)


def compile_lyrics_to_blueprint_v4(
    lyrics_text: str = THE_TRUTH_DEFAULT_LYRICS,
    style_prompt: str = "Slow Gravitational Blues-Rock / Dark Americana, F#-Moll, 78 BPM, Contralto",
    title: str = "The Truth Just Has To Be True",
    key_name: str = "F#m",
    bpm: float = 78.0,
    voice_timbre: str = "Contralto",
    add_chorus_reprise: bool = False,
    genre_id: str = "dark_americana_blues",
    voice_ensemble: str = "",
    voice_range: str = "",
    voice_character: str = "",
    vocal_language: str = "auto",
) -> SongBlueprintV4:
    """Layer-0 < 200 ms 0-MB-VRAM compiler translating lyrics, genre & voice into SongBlueprintV4."""
    clean_text = lyrics_text.strip() if lyrics_text.strip() else THE_TRUTH_DEFAULT_LYRICS
    blocks = _insert_optional_chorus_reprise(_split_raw_sections(clean_text), add_chorus_reprise)
    sections: List[SectionSpecV4] = []
    cur_bar = 1
    for idx, (head, lines) in enumerate(blocks):
        sec = _build_section_spec(head, lines, idx, cur_bar)
        sections.append(sec)
        cur_bar = sec.end_bar + 1
    g_id = genre_id if genre_id in GENRE_CARDS_V4 else "dark_americana_blues"
    valid_key, safe_bpm, auto_k, auto_b = _resolve_key_and_bpm(g_id, key_name, bpm)
    ens, rng, chr_ = _resolve_voice_triad(voice_timbre, voice_ensemble, voice_range, voice_character)
    return SongBlueprintV4(
        title=title,
        style_prompt=style_prompt,
        genre_id=g_id,
        key_name=valid_key,
        bpm=safe_bpm,
        auto_key=auto_k,
        auto_bpm=auto_b,
        voice_timbre=voice_timbre,
        voice_ensemble=ens,
        voice_range=rng,
        voice_character=chr_,
        vocal_language=vocal_language or "auto",
        sections=sections,
        lyrics_words=_extract_clean_words(blocks),
    )


def _count_stopword_hits(words: List[str], vocab: Any) -> int:
    """Count how many words appear in the given stopword set."""
    hits = 0
    for w in words:
        if w.lower() in vocab:
            hits += 1
    return hits


def detect_vocal_language(words: List[str], requested: str = "auto") -> str:
    """Detect vocal language ('en' or 'de') from lyrics vocabulary unless explicitly specified."""
    explicit = {"en": "en", "de": "de", "es": "es", "fr": "fr", "it": "it"}
    req = str(requested).strip().lower()
    if req in explicit:
        return explicit[req]
    de_hits = _count_stopword_hits(words, GERMAN_STOPWORDS)
    en_hits = _count_stopword_hits(words, ENGLISH_STOPWORDS)
    return "de" if (de_hits > en_hits) else "en"


def _acestep_tag_for_section(sec: SectionSpecV4) -> str:
    """Map SectionSpecV4 onto clean ACE-Step 1.5 bracketed structural cue."""
    role_tags = {
        "VACUUM_BRIDGE": "[Bridge - Sparse Breakdown, Drums Drop Out]",
        "CLIMAX_HEAVY": f"[{sec.name} - Full Band Dynamic Climax]",
        "DISSOLVE_OUTRO": "[Outro - Fading Atmospheric Resonance]",
        "CHORUS_OPEN": "[Chorus]",
    }
    return role_tags.get(sec.role, f"[{sec.name}]")


def format_acestep_lyrics(bp: SongBlueprintV4, hook_preview_only: bool = False) -> str:
    """Format blueprint sections into ACE-Step 1.5 square-bracketed lyric sheet."""
    secs = bp.sections
    if hook_preview_only:
        chorus_secs = [s for s in secs if s.role == "CHORUS_OPEN"]
        secs = [chorus_secs[0]] if chorus_secs else secs[:1]
    chunks: List[str] = []
    for sec in secs:
        body = "\n".join(sec.lines)
        chunks.append(f"{_acestep_tag_for_section(sec)}\n{body}")
    return "\n\n".join(chunks)[:4000]


def build_acestep_producer_caption(bp: SongBlueprintV4, extra_vibe: str = "") -> str:
    """Compile Genre Card + Song Idea + 3D Voice Matrix + Dynamic Arc into <510-char producer prompt."""
    g_sound = GENRE_CARDS_V4.get(bp.genre_id, GENRE_CARDS_V4["dark_americana_blues"])["sound"]
    ens_txt = VOICE_ENSEMBLE_DESC.get(bp.voice_ensemble, VOICE_ENSEMBLE_DESC["female"])
    rng_txt = VOICE_RANGE_DESC.get(bp.voice_range, VOICE_RANGE_DESC["low"])
    chr_txt = VOICE_CHARACTER_DESC.get(bp.voice_character, VOICE_CHARACTER_DESC["raspy_blues"])
    idea = bp.style_prompt.strip()
    arc = (
        "Dynamic studio production with a spacious quiet bridge breakdown, "
        "powerful chorus lift, and warm organic acoustic fidelity."
    )
    parts = [
        f"A {g_sound}.",
        f"Featuring an {ens_txt} in a {rng_txt} with {chr_txt}.",
        f"Style notes: {idea}." if idea else "",
        f"Focus: {extra_vibe.strip()}." if extra_vibe.strip() else arc,
    ]
    joined = " ".join(p for p in parts if p)
    return joined[:500]


def build_acestep_conditioning(
    bp: SongBlueprintV4,
    hook_preview_only: bool = False,
    extra_vibe: str = "",
) -> Dict[str, Any]:
    """Assemble complete ACE-Step 1.5 conditioning dictionary from SongBlueprintV4."""
    lang = detect_vocal_language(bp.lyrics_words, bp.vocal_language)
    dur = 26.0 if hook_preview_only else max(30.0, min(255.0, round(bp.duration_sec(), 1)))
    keyscale = "" if bp.auto_key else KEY_TO_ACESTEP_SCALE.get(bp.key_name, "F# minor")
    bpm_val = None if bp.auto_bpm else int(round(bp.bpm))
    return {
        "caption": build_acestep_producer_caption(bp, extra_vibe=extra_vibe),
        "lyrics": format_acestep_lyrics(bp, hook_preview_only=hook_preview_only),
        "vocal_language": lang,
        "bpm": bpm_val,
        "fallback_bpm": int(round(bp.bpm)),
        "keyscale": keyscale,
        "timesignature": "4",
        "duration": dur,
    }

