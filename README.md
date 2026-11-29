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

uv run separate.py song.wav --out my_folder/        # choose the output folder
uv run separate.py song.mp3 --force                 # replace existing outputs
uv run separate.py song.flac --model htdemucs       # the original Demucs v4 model
uv run separate.py song.flac --quality max          # 3-model ensemble, ~2.6x slower
```

- Input: `.mp3`, `.wav` or `.flac`, mono or stereo. The original file is only read, never changed.
- Output: 24-bit WAV at the song's own sample rate and channel count, sample-aligned with it.
- Default model: the vocals specialist of `htdemucs_ft` (1 shift, 25% overlap).
- The instrumental is **original song minus vocals**, so anything the model does not classify
  as vocals stays in it, and acapella + instrumental add back up to the original.
- If the song is mastered close to full scale, both files may be turned down by the same small
  amount (the tool prints how much) to prevent clipping.
- Speed on a 4-core CPU: about 0.33x the song length (a 3.5-minute song takes ~70 s);
  `--quality max` about 0.9x.

### Benchmark

48 MUSDB18 test clips (326 s, exact ground truth), median over clips. SDR in dB (higher is better);
"other kept" is the share of guitar/piano/synth energy that survives in the instrumental.

| Setting | SDR instrumental | SDR vocals | Other kept | CPU s per audio min |
|---|---|---|---|---|
| Previous default: `htdemucs`, instrumental = sum of stems | 12.97 | 8.73 | 81.3% | 20 |
| `--model htdemucs` (instrumental = song - vocals) | 13.07 | 8.73 | 82.9% | 20 |
| **Default: `htdemucs_ft` vocals model** | **13.19** | 8.66 | **84.6%** | **18** |
| `--quality max` | **13.44** | **8.73** | 83.4% | 52 |

Over the 48 clips the default keeps more guitar/piano/synth than the previous default in 44 and
improves instrumental SDR significantly (paired sign test p < 0.001). More shifts or overlap
gained under 0.1 dB for 1.5-6x the time, so they are not used.

Songs, generated audio, model files and `.venv/` are listed in `.gitignore` and are never committed.
