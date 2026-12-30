"""Make the light portraits the site serves: 800 px for pages and a 400 px cut-out for cards, both WebP.

Originals in data/roster/media are never changed. Run again after adding portraits; finished ones are skipped.
    .venv/bin/python scripts/make_web_portraits.py
"""
import argparse
from multiprocessing import Pool
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.ndimage import label


def cut_out(image):
    """The portrait at 400 px with the black that touches its edges made transparent."""
    small = image.convert("RGBA")
    small.thumbnail((400, 400), Image.Resampling.BOX)
    pixels = np.array(small)
    regions, _ = label(pixels[..., :3].max(axis=2) <= 14)
    outside = set(regions[0]) | set(regions[:, 0]) | set(regions[:, -1])
    pixels[np.isin(regions, [r for r in outside if r]), 3] = 0
    return Image.fromarray(pixels)


def make(job):
    source, folder = job
    page, card = (folder / kind / (source.stem + ".webp") for kind in ("media", "thumb"))
    if all(out.is_file() and out.stat().st_mtime >= source.stat().st_mtime for out in (page, card)):
        return 0
    with Image.open(source) as image:
        image.load()
    large = image.convert("RGB")
    large.thumbnail((800, 800), Image.Resampling.LANCZOS)
    large.save(page, "WEBP", quality=85, method=6)
    cut_out(image).save(card, "WEBP", quality=90, method=6)
    return 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--media", type=Path, default=Path("data/roster/media"))
    parser.add_argument("--output", type=Path, default=Path("data/roster/web"))
    args = parser.parse_args()
    for kind in ("media", "thumb"):
        (args.output / kind).mkdir(parents=True, exist_ok=True)
    sources = sorted(p for p in args.media.iterdir() if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"))
    with Pool() as pool:
        made = sum(pool.map(make, [(source, args.output) for source in sources], chunksize=8))
    print(f"{len(sources)} portraits, {made} made or refreshed.")


if __name__ == "__main__":
    main()
