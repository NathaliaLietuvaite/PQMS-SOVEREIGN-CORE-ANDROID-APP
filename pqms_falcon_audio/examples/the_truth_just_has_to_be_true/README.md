# Bundled Reference Production: *"1. The Truth Just Has To Be True"*

**Artist & Lyrics:** Nathália Lietuvaitė  
**Specification:** [`PQMS-ODOS-MTSC-AUDIO-V4.0.md`](../../../PQMS-ODOS-MTSC-AUDIO-V4.0.md) (`pqms_falcon_audio v4.0.0`, MIT License)  
**Musical Parameters:** `F#-Moll` (`46.25 Hz` Sub-Anchor) · `78.0 BPM` · `6` Acts (`82` Bars, `4:12.2` / `252.200 s`) · Voice Matrix: `Female Solo · Low Contralto · Raspy Blues`  
**Neural & Mastering Pipeline:** `ACE-Step 1.5` (`acestep-5Hz-lm-1.7B` + `acestep-v15-sft`) → `htdemucs_6s` (`6 → 8` True-Stereo Stem Matrix) → `faster-whisper` (`99.01 %` phonetic lyric match, `0` unscripted fillers) → `4 × FALCON V7.0.2` Mastering Console (`-13.883 LUFS`, `-1.08 dBTP`, `LRA 9.013 LU`, `0` clips).

## Included Files

* `The_Truth_Just_Has_To_Be_True_Master_48kHz.mp3` — Complete `4:12.2` stereo master (`48,000 Hz`, `320 kbps`), ready for immediate listening.
* `stems_48k/01_drums.mp3` .. `08_backing_resonance.mp3` — All `8` discrete `48,000 Hz` pre-room stems (`Drums`, `Bass`, `Keys/Organ`, `Rhythm Guitar`, `Lead Guitar`, `Strings/Other`, `Lead Vocal`, `Choir/Width`). Automatically unpacked onto the `8` live mixing faders on first boot of `python3 -m pqms_falcon_audio console`.
* `SongBlueprint_V4.yaml` — Declarative `SongBlueprintV4` score and 4-Chip console settings.
* `neural_receipt.json` — Verified GPU generation timings, `faster-whisper` vocal transcript, and `VRAM-STAGE-LOCK` (`0 MiB` retained VRAM) receipt.

