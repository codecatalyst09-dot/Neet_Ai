"""Turns rendered PNG frames into the small WebP files the website uses.   python web_images.py RENDER_DIR"""

import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image

SRC = Path(sys.argv[1])
WEB = Path(__file__).resolve().parents[2] / "apps/web"
ART = WEB / "public/art"
COLS, ROWS = 8, 6  # must match .spin in globals.css


def save(im, path, q, width=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    if width and width != im.width:
        im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
    im.save(path, "WEBP", quality=q, alpha_quality=85, method=6)


def smooth(t):
    t = np.clip(t, 0, 1)
    return t * t * (3 - 2 * t)


def load(p, oval=True):
    """A render with its shadow tinted like ink and faded out before the picture's border, so no straight edge shows."""
    a = np.asarray(Image.open(p).convert("RGBA")).astype(np.float32)
    h, w = a.shape[:2]
    y, x = np.mgrid[0:h, 0:w]
    if oval:
        fade = smooth((1 - np.hypot((x - w / 2) / (w / 2), (y - h / 2) / (h / 2))) / 0.55)
    else:
        fade = smooth(np.minimum.reduce([x, y, w - 1 - x, h - 1 - y]) / (0.09 * min(w, h)))
    shadow = (a[..., :3].max(axis=2) < 70) & (a[..., 3] < 235)
    soft = np.clip((a[..., 3] - 10) / 245, 0, 1) * 255 * fade * 0.8  # the first few percent is only haze
    a[..., 3] = np.where(shadow, soft, a[..., 3])
    a[..., :3] = np.where(shadow[..., None], np.array([10, 16, 48], np.float32), a[..., :3])
    return Image.fromarray(a.round().astype(np.uint8), "RGBA")


def frame(p):
    im, n = load(p, oval=False), p.stem.split("-")[1]
    save(im, ART / f"sheet/l/{n}.webp", 74)
    save(im, ART / f"sheet/s/{n}.webp", 68, 960)


for name in ("mark", "papers", "macro"):
    if (p := SRC / f"{name}-000.png").exists():
        save(load(p), ART / f"{name}.webp", 86)
if (p := SRC / "mark-000.png").exists():  # the browser tab icon: the same object, cropped close
    im = load(p)
    solid = im.getchannel("A").point(lambda v: 255 if v > 235 else 0).getbbox()
    side = max(solid[2] - solid[0], solid[3] - solid[1]) + 20
    x, y = (solid[0] + solid[2] - side) // 2, (solid[1] + solid[3] - side) // 2
    icon = im.crop((x, y, x + side, y + side)).resize((192, 192), Image.LANCZOS)
    icon.save(WEB / "app/icon.png", optimize=True)
    icon.save(WEB / "app/favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])
for name in ("physics", "chemistry", "biology"):
    if len(ps := sorted(SRC.glob(f"{name}-*.png"))) == COLS * ROWS:
        w = Image.open(ps[0]).width
        sheet = Image.new("RGBA", (w * COLS, w * ROWS))
        for i, p in enumerate(ps):
            sheet.paste(Image.open(p), (i % COLS * w, i // COLS * w))
        save(sheet, ART / f"{name}.webp", 78)
with ThreadPoolExecutor(6) as pool:
    list(pool.map(frame, sorted(SRC.glob("sheet-*.png"))))
if (c := SRC / "sheet-counts.json").exists():
    shutil.copy(c, WEB / "components/landing/sheet-counts.json")
files = [f for f in ART.rglob("*.webp")]
print(len(files), "files,", round(sum(f.stat().st_size for f in files) / 1e6, 1), "MB")
