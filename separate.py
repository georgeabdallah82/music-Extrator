"""Split a song into an acapella (vocals) and an instrumental with Demucs.

Usage:
    uv run separate.py path/to/song.mp3
    uv run separate.py path/to/song.flac --model htdemucs --out output/
    uv run separate.py path/to/song.wav --quality max

Writes <song>_acapella.wav and <song>_instrumental.wav (24-bit PCM) into the
output folder, at the song's own sample rate and channel count, sample-aligned
with it. The input file is only ever read, never modified.

How it works: a Demucs model estimates the vocals; the instrumental is the
original song minus those vocals. Nothing that the model does not classify as
vocals is removed from the instrumental. (Summing Demucs' drums/bass/other stems
instead loses guitar, piano and synth parts; see the README benchmark.)
"""

from __future__ import annotations

import argparse
import math
import os
import random
import sys
import tempfile
import time
from pathlib import Path

SUPPORTED = {".mp3", ".wav", ".flac"}
MODEL_SR = 44100  # every Demucs v4 model runs at 44.1 kHz stereo

# Model choices. Each entry lists (pretrained name, sub-model index or None).
# htdemucs_ft is a bag of four single-stem specialists; index 3 is the vocals
# specialist, which produces exactly the bag's vocals at a quarter of the cost.
MODELS = {
    "htdemucs_ft": [("htdemucs_ft", 3)],
    "htdemucs": [("htdemucs", None)],
}
# --quality max: average the vocal estimates of three models.
ENSEMBLE = [("htdemucs", None), ("htdemucs_ft", 3), ("htdemucs_6s", None)]
DEFAULT_MODEL = "htdemucs_ft"
SHIFTS, OVERLAP = 1, 0.25  # benchmarked: more shifts/overlap gave <0.1 dB for 1.5-6x the time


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
        "--model", choices=list(MODELS), default=None,
        help=f"htdemucs_ft (default: fine-tuned vocals model, best instrumental "
             f"preservation) or htdemucs (the original v4 model)",
    )
    p.add_argument(
        "--quality", choices=("standard", "max"), default="standard",
        help="max: average three models' vocals (htdemucs + htdemucs_ft + "
             "htdemucs_6s); highest benchmark SDR, ~2.6x slower. Cannot be "
             "combined with --model.",
    )
    p.add_argument(
        "--force", action="store_true",
        help="Replace output files that already exist",
    )
    args = p.parse_args(argv)
    if args.quality == "max" and args.model is not None:
        p.error("--quality max uses its own set of models; leave out --model")
    return args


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


def estimate_vocals(models, wav, device):
    """Average vocal estimate of the given models for a 44.1 kHz stereo tensor."""
    import torch
    from demucs.apply import apply_model
    from demucs.pretrained import get_model

    # Same normalisation as the demucs CLI.
    ref = wav.mean(0)
    mean, std = ref.mean(), ref.std()
    x = ((wav - mean) / std)[None]

    total = None
    for name, sub in models:
        bag = get_model(name)
        model = bag.models[sub] if sub is not None else bag
        model.eval()
        label = f"{name} (vocals model)" if sub is not None else name
        print(f"Separating with {label} on {device} ...", flush=True)
        random.seed(0)
        torch.manual_seed(0)  # reproducible random time shift
        with torch.no_grad():
            out = apply_model(model, x, device=device, shifts=SHIFTS, split=True,
                              overlap=OVERLAP, progress=True)[0]
        vocals = out[model.sources.index("vocals")] * std + mean
        total = vocals if total is None else total + vocals
    return total / len(models)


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
    import julius
    import torch
    from demucs.audio import AudioFile, convert_audio

    device = "cuda" if torch.cuda.is_available() else "cpu"
    torch.set_num_threads(os.cpu_count() or 1)

    print(f"Reading {src.name} ...", flush=True)
    try:
        audio = AudioFile(src)
        sr = audio.samplerate()
        song = audio.read(streams=0)  # native sample rate and channels, float32
    except Exception:  # ffmpeg/ffprobe decode errors, corrupt files
        fail(f"could not decode {src.name}; is it a valid, non-corrupt audio file?")
    channels, length = song.shape
    if length == 0:
        fail(f"{src.name} contains no audio")
    if channels > 2:
        fail(f"{src.name} has {channels} channels; only mono and stereo are supported "
             "(downmix it to stereo first)")
    seconds = length / sr

    if args.quality == "max":
        models, label = ENSEMBLE, "max quality (3-model ensemble)"
    else:
        name = args.model or DEFAULT_MODEL
        models, label = MODELS[name], name

    wav = convert_audio(song, sr, MODEL_SR, 2)  # model input: 44.1 kHz stereo
    if wav.mean(0).std() == 0:
        fail(f"{src.name} is silent")

    print(f"Separating {seconds:.1f}s of audio, {label} "
          "(this can take a few minutes on CPU) ...", flush=True)
    t0 = time.monotonic()
    vocals = estimate_vocals(models, wav, device)
    elapsed = time.monotonic() - t0

    # Bring the vocals back to the song's own sample rate, length and channels,
    # then subtract: instrumental + vocals == original song, sample for sample.
    if sr != MODEL_SR:
        vocals = julius.resample_frac(vocals, MODEL_SR, sr)
    if vocals.shape[-1] < length:
        vocals = torch.nn.functional.pad(vocals, (0, length - vocals.shape[-1]))
    vocals = vocals[:, :length]
    if channels == 1:
        vocals = vocals.mean(0, keepdim=True)
    accomp = song - vocals

    # 24-bit PCM clips above full scale; if needed, turn both files down by the
    # same amount so they still add up to (a quieter copy of) the song.
    peak = float(max(vocals.abs().max(), accomp.abs().max()))
    gain = 1.0
    if peak > 0.999:
        gain = 0.999 / peak
        vocals, accomp = vocals * gain, accomp * gain

    write_wav(acapella, vocals.T.cpu().numpy(), sr)
    write_wav(instrumental, accomp.T.cpu().numpy(), sr)

    print(f"\nDone in {elapsed:.1f}s ({elapsed / seconds:.2f}x song length).")
    if gain < 1.0:
        print(f"Note: both files were turned down by {-20 * math.log10(gain):.2f} dB "
              "(the same amount) to prevent clipping.")
    print(f"  Vocals:       {acapella}")
    print(f"  Instrumental: {instrumental}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
