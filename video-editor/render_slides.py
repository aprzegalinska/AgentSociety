#!/usr/bin/env python3
"""
Render slide images directly from a .pptx by extracting text via python-pptx
and drawing a clean layout with PIL.

This is the fallback path when LibreOffice isn't available (e.g. inside this
sandbox). For pixel-accurate rendering of your original design, prefer
`pptx_to_slides.sh` which shells out to LibreOffice locally.

Usage:
  python render_slides.py deck.pptx slides/
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation

W, H = 1920, 1080
MARGIN = 96
BG = (250, 248, 243)        # warm off-white
INK = (28, 32, 30)           # near-black
ACCENT = (45, 80, 22)        # forest green (matches frame)
MUTED = (110, 115, 110)


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    candidates_regular = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ]
    candidates_bold = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ]
    for p in (candidates_bold if bold else candidates_regular):
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def extract_slide_content(slide):
    """Return (eyebrow, title, body_lines) heuristically."""
    blocks: list[str] = []
    for sh in slide.shapes:
        if not sh.has_text_frame:
            continue
        for para in sh.text_frame.paragraphs:
            txt = "".join(r.text for r in para.runs).strip()
            if txt:
                blocks.append(txt)
    if not blocks:
        return "", "", []
    eyebrow = blocks[0] if blocks[0].isupper() or len(blocks[0]) < 60 else ""
    rest = blocks[1:] if eyebrow else blocks
    title = rest[0] if rest else ""
    body = rest[1:] if rest else []
    return eyebrow, title, body


def wrap(text: str, font, max_w: int, draw) -> list[str]:
    words = text.split()
    lines, cur = [], ""
    for w in words:
        trial = f"{cur} {w}".strip()
        if draw.textlength(trial, font=font) <= max_w:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def render(slide_idx: int, total: int, eyebrow: str, title: str, body: list[str], out: Path):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)

    # Accent bar
    d.rectangle((0, 0, 16, H), fill=ACCENT)

    f_eyebrow = _font(28, bold=True)
    f_title = _font(72, bold=True)
    f_body = _font(36)
    f_meta = _font(22)

    x = MARGIN
    y = MARGIN
    max_w = W - 2 * MARGIN

    if eyebrow:
        d.text((x, y), eyebrow.upper(), fill=ACCENT, font=f_eyebrow)
        y += 56

    if title:
        for line in wrap(title, f_title, max_w, d):
            d.text((x, y), line, fill=INK, font=f_title)
            y += 84
        y += 24

    d.line((x, y, x + 120, y), fill=ACCENT, width=4)
    y += 40

    for item in body:
        for line in wrap(item, f_body, max_w, d):
            if y > H - MARGIN - 60:
                break
            d.text((x, y), line, fill=INK, font=f_body)
            y += 50
        y += 18
        if y > H - MARGIN - 60:
            break

    meta = f"{slide_idx} / {total}   ·   AI Consultants   ·   Aleksandra Przegalinska"
    d.text((MARGIN, H - 50), meta, fill=MUTED, font=f_meta)

    img.save(out, "PNG", optimize=True)


def main():
    if len(sys.argv) != 3:
        sys.exit("usage: python render_slides.py deck.pptx slides_dir/")
    pptx_path = Path(sys.argv[1])
    out_dir = Path(sys.argv[2])
    out_dir.mkdir(parents=True, exist_ok=True)

    prs = Presentation(pptx_path)
    total = len(prs.slides)
    for i, slide in enumerate(prs.slides, 1):
        eyebrow, title, body = extract_slide_content(slide)
        out = out_dir / f"slide-{i:02d}.png"
        render(i, total, eyebrow, title, body, out)
        print(f"  {out}  ({title[:60]})")
    print(f"Done. {total} slides → {out_dir}")


if __name__ == "__main__":
    main()
