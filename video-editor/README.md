# Talk + Slides Auto-Editor

Merges a talking-head recording with a slide deck. When the speaker looks at the
camera, the speaker is shown; when they look sideways, the corresponding slide
covers them full-screen. The final video is wrapped in a forest-green frame.

## What you need

- Python 3.10+
- `ffmpeg` and `ffprobe` on your PATH
  - macOS: `brew install ffmpeg`
  - Ubuntu/Debian: `sudo apt install ffmpeg`
- Your talk video as a single file (`.mp4`, `.mov`, etc.)
- Your slides as a folder of images (PNG or JPG), named so that they sort in
  presentation order — e.g. `01.png`, `02.png`, ... or `slide-01.png`, ...

### Slide images

Pre-rendered slides for the *AI Consultants* deck are already in `slides/`
(generated from `194672ed-7N_AI_Consultants_1.pptx` via `render_slides.py`).
They're clean text-only reconstructions, not pixel-perfect copies of the
original design.

For pixel-accurate slides matching your deck:

```bash
# requires libreoffice + poppler-utils locally
./pptx_to_slides.sh ~/Downloads/194672ed-7N_AI_Consultants_1.pptx slides/
```

(LibreOffice doesn't run in the cloud sandbox where these files were
committed, which is why the fallback renderer was used.)

If you have any other deck as a PDF:

```bash
mkdir slides
pdftoppm -png -r 150 deck.pdf slides/slide
```

## Install

```bash
cd video-editor
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Run

Dry run first — prints the edit plan without rendering, so you can sanity-check
the gaze detection and slide assignments:

```bash
python edit.py path/to/talk.mp4 path/to/slides/ out.mp4 --dry-run
```

Then for real:

```bash
python edit.py path/to/talk.mp4 path/to/slides/ out.mp4
```

A 15-minute 1080p video takes roughly 5–15 minutes to process on a modern
laptop. Most of the time is the ffmpeg render at the end.

## Tuning

If too many slides are being inserted (you face the camera but it thinks you're
looking away), raise the thresholds:

```bash
python edit.py talk.mp4 slides/ out.mp4 --threshold 0.25 --yaw-threshold 0.12
```

If not enough slides appear (you look away but the speaker stays):

```bash
python edit.py talk.mp4 slides/ out.mp4 --threshold 0.12 --yaw-threshold 0.05
```

Other flags:

- `--min-seg 2.0` — collapse any speaker/slide segment shorter than 2 s (avoids
  jittery cuts when your gaze flickers).
- `--border-px 60` — thicker green border.
- `--color 0x00A86B` — different border color (any ffmpeg color: hex `0xRRGGBB`,
  `#RRGGBB`, or named like `green`).

## How it decides which slide to show

The script splits the total talk duration evenly across `N` slides (where `N`
is the number of images in your slide folder), then for each "looking away"
segment it picks the slide whose time-slice contains the midpoint of that
segment.

This is good enough when your talk pacing roughly matches the slide order. If
your pacing is uneven, the cleanest fix is to re-run with a different number of
slide images (duplicate slides you spend longer on, drop ones you skip), or
swap to a timestamp-driven approach (not implemented here — ask if you want
it).

## What gets committed vs. ignored

The script writes to whatever output path you give it. Don't commit your
finished `.mp4` to the repo — it's typically tens to hundreds of MB.
