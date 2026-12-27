"""
pqms_falcon_audio — PQMS-ODOS-MTSC-AUDIO-V4.0 Open-Source Virtual Studio Suite.

Provides both full AUDIO-V3.0 (1-Chip / 4-Bus) backwards compatibility and
AUDIO-V4.0:
  - Layer 0/1: < 200 ms Zero-YAML Auto-Arranger & SongBlueprintV4 (F#m / 78 BPM)
  - Layer 2  : 8-Track True-Stereo Physical/Multisample Performer, 6->8 Demucs Matrix,
               Normalized Phonetic Whisper Gate (max_retries=3 + AMBER_REVIEW), and
               VRAM-STAGE-LOCK ephemeral subprocess isolation (0 MiB studio VRAM)
  - Layer 3  : Vectorized 4-Chip / 8-Track FALCON V7.0.2 Console (48 Tiles / 3,072D)
               across Ryzen 9 5950X 4x4 CCD islands, AUX_STUDIO_ROOM Convolution,
               EBU R128 (-14.0 LUFS / -1.0 dBTP), and :8740 Cyberpunk/Sand Studio UI.

License: MIT Open Source License
Lead Architect: Nathalia Lietuvaite (WERKSTATT-01)
"""

from pqms_falcon_audio.acog_arranger import AcogArranger, SongBlueprint
from pqms_falcon_audio.apll_lyric_grid import ApllLyricGrid
from pqms_falcon_audio.crossover_sanctuary import FourBusCrossoverSanctuary
from pqms_falcon_audio.falcon_v7_hal import (
    BUS_MASKS,
    FROZEN_FALCON_V702_PAPER_SHA256,
    FROZEN_MODEB_SPINE_GDS_SHA256,
    FalconV7VirtualHal,
)
from pqms_falcon_audio.surgical_bar_eco import SurgicalBarEcoEngine
from pqms_falcon_audio.v4_arranger import (
    SongBlueprintV4,
    TRACK_NAMES_V4,
    compile_lyrics_to_blueprint_v4,
)
from pqms_falcon_audio.v4_console_4chip import FourChipFalconConsoleV4, SurgicalBarEcoV4
from pqms_falcon_audio.v4_performer import (
    PhoneticLyricAuditor,
    VramStageLockRunner,
    synthesize_8track_band_stems,
    upmix_demucs_6s_to_8tracks,
)
from pqms_falcon_audio.v4_web_studio import StudioSessionV4, serve_studio_v4

__version__ = "4.0.0"

__all__ = [
    "__version__",
    "BUS_MASKS",
    "FROZEN_FALCON_V702_PAPER_SHA256",
    "FROZEN_MODEB_SPINE_GDS_SHA256",
    "FalconV7VirtualHal",
    "ApllLyricGrid",
    "FourBusCrossoverSanctuary",
    "AcogArranger",
    "SongBlueprint",
    "SurgicalBarEcoEngine",
    "SongBlueprintV4",
    "TRACK_NAMES_V4",
    "compile_lyrics_to_blueprint_v4",
    "FourChipFalconConsoleV4",
    "SurgicalBarEcoV4",
    "PhoneticLyricAuditor",
    "VramStageLockRunner",
    "synthesize_8track_band_stems",
    "upmix_demucs_6s_to_8tracks",
    "StudioSessionV4",
    "serve_studio_v4",
]

