# music-Extrator

Split a song into **vocals (acapella)** and **instrumental** with [Demucs](https://github.com/facebookresearch/demucs) v4, running locally on CPU (or GPU if present). Free and open source; no paid services.

## Setup

Requires [uv](https://docs.astral.sh/uv/) and `ffmpeg`.

```bash
uv sync    # Python 3.12, CPU-only PyTorch 2.5.1, demucs 4.0.1
```

The model weights (~80 MB for `htdemucs`) download automatically on first use to `~/.cache/torch/hub/checkpoints/`.

## Usage

```bash
uv run separate.py uploads/summer_song.mp3
# -> output/summer_song_acapella.wav
# -> output/summer_song_instrumental.wav

uv run separate.py song.flac --model htdemucs_ft   # higher quality, ~3-4x slower
uv run separate.py song.wav --out my_folder/        # choose the output folder
uv run separate.py song.mp3 --force                 # replace existing outputs
```

- Input: `.mp3`, `.wav` or `.flac`. The original file is only read, never changed.
- Output: 44.1 kHz stereo, 24-bit WAV. The instrumental is everything except the vocals.
- Speed on a 4-core CPU: about 0.35x the song length with `htdemucs` (a 3.5-minute song takes ~75 s).

Songs, generated audio, model files and `.venv/` are listed in `.gitignore` and are never committed.
