"""2D cartoon hosts with a fully animated, drawn mouth (CPU, Pillow).

assets/toon/HostN.png is a flat cartoon portrait with its mouth erased;
HostN.json gives the mouth position, colours and eye circles. Every frame a
vector mouth is drawn whose openness, width and roundness follow the voice
(loudness envelope + Spanish letter visemes from Edge TTS word timings), so
the motion is continuous like a real cartoon. Blinks draw a closed eyelid.
"""
import json
import math
import random
import subprocess
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw

import podcast_lipsync as _ls

ASSETS = Path(__file__).parent / "assets" / "toon"
DIM_COLOR = (46, 40, 84)
WORK = 600          # working canvas size (px) for the cropped portrait
SS = 4              # supersampling for mouth / eyelid patches


def available(host="Host1"):
    return (ASSETS / f"{host}.png").exists() and (ASSETS / f"{host}.json").exists()


@lru_cache(maxsize=4)
def _kit(host):
    cfg = json.loads((ASSETS / f"{host}.json").read_text(encoding="utf-8"))
    img = Image.open(ASSETS / f"{host}.png").convert("RGB")
    cx0, cy0, cx1, cy1 = cfg["crop"]
    k = WORK / (cx1 - cx0)
    base = img.crop((cx0, cy0, cx1, cy1)).resize((WORK, WORK), Image.LANCZOS)
    P = lambda x, y: ((x - cx0) * k, (y - cy0) * k)
    mx, my = P(*cfg["mouth"])
    eyes = [(*P(ex, ey), r * k) for ex, ey, r in cfg["eyes"]]
    return dict(base=base, k=k, mx=mx, my=my, mw=cfg["mouth_w"] * k, skin=tuple(cfg["skin"]),
                line=tuple(cfg["line"]), eyes=eyes, lashes=cfg.get("lashes", False))


def _mouth_patch(kit, op, wide, rnd_):
    """Draw the mouth on a supersampled patch; returns (patch RGBA, x, y)."""
    mw = kit["mw"]
    pw, ph = int(mw * 1.9), int(mw * 1.5)
    W, H = pw * SS, ph * SS
    cx, cy = W / 2, H * 0.34
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    half_w = mw * SS / 2 * wide * (1 + 0.06 * op)
    smile = mw * SS * 0.12 * (1 - 0.5 * op)
    lw = max(2, int(mw * SS * 0.085))
    line = kit["line"]
    n = 36
    if op < 0.07:
        pts = []
        for i in range(n + 1):
            x = -1 + 2 * i / n
            pts.append((cx + x * half_w * 0.92, cy + smile * (1 - x * x)))
        d.line(pts, fill=line, width=lw, joint="curve")
        for px, py in (pts[0], pts[-1]):
            d.ellipse((px - lw / 2, py - lw / 2, px + lw / 2, py + lw / 2), fill=line)
    else:
        h = mw * SS * 0.62 * op
        ut = 0.16 + 0.32 * rnd_                   # upper lip arch (rounder for o/u)
        pb = 0.75 - 0.28 * rnd_                   # bottom curve fullness
        top, bot = [], []
        for i in range(n + 1):
            x = -1 + 2 * i / n
            q = max(0.0, 1 - x * x)
            top.append((cx + x * half_w, cy + smile * q * 0.5 - h * ut * q ** 0.6))
            bot.append((cx + x * half_w, cy + smile * q * 0.5 + h * q ** pb))
        poly = top + bot[::-1]
        mask = Image.new("L", (W, H), 0)
        ImageDraw.Draw(mask).polygon(poly, fill=255)
        inner = Image.new("RGBA", (W, H), (96, 28, 40, 255))
        di = ImageDraw.Draw(inner)
        # tongue
        ty = cy + h * 0.55
        di.ellipse((cx - half_w * 0.62, ty, cx + half_w * 0.62, ty + h * 0.9), fill=(232, 112, 124, 255))
        # upper teeth
        if op > 0.22:
            th = h * (0.24 if rnd_ < 0.5 else 0.16)
            ttop = min(p[1] for p in top) - 2
            di.rectangle((cx - half_w, ttop, cx + half_w, cy + smile * 0.5 - h * ut * 0.4 + th),
                         fill=(255, 255, 255, 255))
        lay.paste(inner, (0, 0), mask)
        d = ImageDraw.Draw(lay)
        d.line(poly + [poly[0]], fill=line, width=lw, joint="curve")
    patch = lay.resize((pw, ph), Image.LANCZOS)
    return patch, int(kit["mx"] - pw / 2), int(kit["my"] - ph * 0.34)


def _eye_skin(kit, ex, ey, R):
    """Median skin colour on a ring just outside the eye."""
    base = kit["base"]
    px = []
    for a in range(0, 360, 10):
        t = math.radians(a)
        x, y = int(ex + (R + 6) * math.cos(t)), int(ey + (R + 6) * math.sin(t))
        if 0 <= x < base.width and 0 <= y < base.height:
            c = base.getpixel((x, y))
            if sum(c) > 500:                      # skip hair, lashes, glasses
                px.append(c)
    if not px:
        return kit["skin"]
    return tuple(sorted(v[i] for v in px)[len(px) // 2] for i in range(3))


def _eyelids(img, kit, amount):
    """amount 0..1: lid sweeps down; near 1 a closed curved lash line."""
    if amount < 0.05:
        return img
    lash = (64, 38, 32)
    for ex, ey, r in kit["eyes"]:
        R = r * 1.1
        skin = kit.setdefault(("skin", ex), _eye_skin(kit, ex, ey, R))
        W = int(R * 2 + 12) * SS
        c, rr = W / 2, R * SS
        m = Image.new("L", (W, W), 0)
        md = ImageDraw.Draw(m)
        md.ellipse((c - rr, c - rr, c + rr, c + rr), fill=255)
        lay = Image.new("RGBA", (W, W), (0, 0, 0, 0))
        if amount < 0.85:
            y = c - rr + 2 * rr * amount
            md.rectangle((0, y, W, W), fill=0)
            lay.paste(Image.new("RGBA", (W, W), skin + (255,)), (0, 0), m)
            d = ImageDraw.Draw(lay)
            half = math.sqrt(max(0.0, rr * rr - (y - c) ** 2))
            d.line((c - half, y, c + half, y), fill=lash, width=int(rr * 0.1))
        else:
            lay.paste(Image.new("RGBA", (W, W), skin + (255,)), (0, 0), m)
            d = ImageDraw.Draw(lay)
            d.arc((c - rr * 0.78, c - rr * 0.75, c + rr * 0.78, c + rr * 0.4), 18, 162,
                  fill=lash, width=int(rr * 0.11))
        small = lay.resize((W // SS, W // SS), Image.LANCZOS)
        img.paste(small, (int(ex - W / SS / 2), int(ey - W / SS / 2)), small)
    return img


@lru_cache(maxsize=4)
def _circle(size):
    m = Image.new("L", (size * 2, size * 2), 0)
    ImageDraw.Draw(m).ellipse((0, 0, size * 2 - 1, size * 2 - 1), fill=255)
    return m.resize((size, size), Image.LANCZOS)


def still(host, size, dim=False, open_=0.0):
    kit = _kit(host)
    img = kit["base"].copy()
    patch, x, y = _mouth_patch(kit, open_, 1.04, 0.0)
    img.paste(patch, (x, y), patch)
    fr = img.resize((size, size), Image.LANCZOS)
    if dim:
        fr = Image.blend(fr, Image.new("RGB", (size, size), DIM_COLOR), 0.34)
    fr = fr.convert("RGBA")
    fr.putalpha(_circle(size))
    return fr


def render_track(host, active, audio_path, duration, boundaries, fps, size, out_path, seed=0):
    kit = _kit(host)
    n = max(1, int(round(duration * fps)))
    rnd = random.Random(seed * 7919 + (11 if host == "Host1" else 23))
    if active:
        loud = _ls.loudness(audio_path, n, fps)
        ph = _ls.phoneme_track(boundaries, n, fps)
    else:
        loud, ph = [0.0] * n, [None] * n
    blink = [0.0] * n
    t = rnd.uniform(0.5, 2.2)
    curve = (0.4, 0.9, 1.0, 1.0, 0.6, 0.2)
    while int(t * fps) < n:
        i = int(t * fps)
        for j, v in enumerate(curve):
            if i + j < n:
                blink[i + j] = max(blink[i + j], v)
        t += rnd.uniform(2.2, 5.0)

    proc = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{size}x{size}",
         "-r", str(fps), "-i", "-", "-c:v", "qtrle", str(out_path)], stdin=subprocess.PIPE)
    circle = _circle(size)
    dim = None if active else Image.new("RGB", (size, size), DIM_COLOR)
    env = op = 0.0
    wide, rround = 1.0, 0.0
    last_key = last_bytes = None
    try:
        for i in range(n):
            x = loud[i]
            env = env + (0.7 if x > env else 0.3) * (x - env)
            p = ph[i]
            cap, shape = p if p else (1.0, 1.0)
            target = max(0.0, min(1.0, (env - 0.10) / 0.7)) * cap
            if p is None and env < 0.12:
                target = 0.0
            op += 0.5 * (target - op)
            tw = shape if op > 0.1 else 1.0
            wide += 0.4 * (tw - wide)
            rround += 0.4 * (max(0.0, min(1.0, (1.0 - tw) / 0.24)) - rround)
            key = (round(op, 2), round(wide, 2), round(rround, 1), round(blink[i], 1))
            if key == last_key:
                proc.stdin.write(last_bytes)
                continue
            img = kit["base"].copy()
            patch, px, py = _mouth_patch(kit, op, wide, rround)
            img.paste(patch, (px, py), patch)
            img = _eyelids(img, kit, blink[i])
            fr = img.resize((size, size), Image.LANCZOS)
            if dim is not None:
                fr = Image.blend(fr, dim, 0.34)
            fr = fr.convert("RGBA")
            fr.putalpha(circle)
            last_key, last_bytes = key, fr.tobytes()
            proc.stdin.write(last_bytes)
    finally:
        proc.stdin.close()
        proc.wait()
    return out_path
