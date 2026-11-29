"""Split a song into an acapella (vocals) and an instrumental with Demucs.

Usage:
    uv run separate.py path/to/song.mp3
    uv run separate.py path/to/song.flac --model htdemucs_ft --out output/

Writes <song>_acapella.wav and <song>_instrumental.wav (44.1 kHz, 24-bit PCM)
into the output folder. The input file is only ever read, never modified.
"""

from __future__ import annotations

import argparse
import math
import os
import sys
import tempfile
import time
from pathlib import Path

SUPPORTED = {".mp3", ".wav", ".flac"}
MODELS = ("htdemucs", "htdemucs_ft")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Extract vocals and instrumental from a song with Demucs."
    )
    p.add_argument("input", type=Path, help="Song file (.mp3, .wav or .flac)")
    p.add_argument(
        "--out", type=Path, default=Path("output"),
        help="Folder for the two WAV files (default: output/)",
    )
    p.add_argument(
        "--model", choices=MODELS, default="htdemucs",
        help="htdemucs (default, faster) or htdemucs_ft (higher quality, ~4x slower)",
    )
    p.add_argument(
        "--force", action="store_true",
        help="Replace output files that already exist",
    )
    return p.parse_args(argv)


def fail(msg: str) -> None:
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(1)


def write_wav(path: Path, audio, samplerate: int) -> None:
    """Write via a temp file in the same folder, then rename (no half-written files)."""
    import soundfile as sf

    fd, tmp = tempfile.mkstemp(suffix=".wav", dir=path.parent)
    os.close(fd)
    try:
        sf.write(tmp, audio, samplerate, subtype="PCM_24")
        # mkstemp makes the file owner-only (0600); give it normal permissions.
        umask = os.umask(0)
        os.umask(umask)
        os.chmod(tmp, 0o666 & ~umask)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    src: Path = args.input.expanduser().resolve()

    if not src.is_file():
        fail(f"file not found: {args.input}")
    if src.suffix.lower() not in SUPPORTED:
        fail(f"unsupported format '{src.suffix}'. Use one of: {', '.join(sorted(SUPPORTED))}")

    out_dir: Path = args.out.expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = src.stem
    acapella = out_dir / f"{stem}_acapella.wav"
    instrumental = out_dir / f"{stem}_instrumental.wav"

    for target in (acapella, instrumental):
        if target == src or (target.exists() and target.samefile(src)):
            fail(f"output {target} would overwrite the input song; choose another --out")
        if target.exists() and not args.force:
            fail(f"{target} already exists (use --force to replace it)")

    # Heavy imports only after the arguments are known to be good.
    import torch
    from demucs.apply import apply_model
    from demucs.audio import AudioFile
    from demucs.pretrained import get_model

    device = "cuda" if torch.cuda.is_available() else "cpu"
    torch.set_num_threads(os.cpu_count() or 1)

    print(f"Loading model {args.model} on {device} ...", flush=True)
    model = get_model(args.model)
    model.eval()
    if "vocals" not in model.sources:
        fail(f"model {args.model} has no vocals stem")

    print(f"Reading {src.name} ...", flush=True)
    try:
        wav = AudioFile(src).read(
            streams=0, samplerate=model.samplerate, channels=model.audio_channels
        )
    except Exception:  # ffmpeg/ffprobe decode errors, corrupt files
        fail(f"could not decode {src.name}; is it a valid, non-corrupt audio file?")
    if wav.numel() == 0:
        fail(f"{src.name} contains no audio")
    in_seconds = wav.shape[-1] / model.samplerate

    # Same normalisation as the demucs CLI.
    ref = wav.mean(0)
    mean, std = ref.mean(), ref.std()
    if std == 0:
        fail(f"{src.name} is silent")
    wav = (wav - mean) / std

    print(f"Separating {in_seconds:.1f}s of audio (this can take a few minutes on CPU) ...",
          flush=True)
    t0 = time.monotonic()
    with torch.no_grad():
        sources = apply_model(
            model, wav[None], device=device, shifts=1, split=True,
            overlap=0.25, progress=True,
        )[0]
    elapsed = time.monotonic() - t0
    sources = sources * std + mean

    v = model.sources.index("vocals")
    vocals = sources[v]
    accomp = sources.sum(0) - vocals  # everything that is not vocals

    # 24-bit PCM clips above full scale; if needed, scale both stems by the
    # same factor so they still add back up to (a quieter copy of) the song.
    peak = float(max(vocals.abs().max(), accomp.abs().max()))
    gain = 1.0
    if peak > 0.999:
        gain = 0.999 / peak
        vocals, accomp = vocals * gain, accomp * gain

    write_wav(acapella, vocals.T.cpu().numpy(), model.samplerate)
    write_wav(instrumental, accomp.T.cpu().numpy(), model.samplerate)

    print(f"\nDone in {elapsed:.1f}s ({elapsed / in_seconds:.2f}x song length).")
    if gain < 1.0:
        print(f"Note: both stems were lowered by {20 * math.log10(gain):.2f} dB "
              "to avoid clipping.")
    print(f"  Vocals:       {acapella}")
    print(f"  Instrumental: {instrumental}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
