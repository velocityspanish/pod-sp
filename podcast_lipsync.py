"""Smooth phoneme-aware lip-sync for the AI host sprites (CPU only, Pillow).

Per video frame:
  openness  - from the voice loudness envelope (fast attack, slower release),
              capped by the current sound (a > o > e > u > consonant, m/b/p closed)
  mouth     - continuous blend closed -> half -> open sprite (mouth region only)
  shape     - lips rounded (o/u) or spread (e/i) by resizing the mouth region
  jaw       - lower face drops a little with openness
  eyes      - smooth blinks, small continuous head sway
Frames are piped to ffmpeg as raw RGBA and stored as an alpha .mov per turn.
"""
import array
import math
import random
import re
import subprocess
import unicodedata
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

ASSETS = Path(__file__).parent / "assets" / "hosts"
DIM_COLOR = (46, 40, 84)


# ---- sprites ------------------------------------------------------------------
@lru_cache(maxsize=8)
def _kit(host):
    def ld(m, b):
        return Image.open(ASSETS / f"{host}_m{m}_b{b}.png").convert("RGB")
    base, half, opn, blink = ld(0, 0), ld(1, 0), ld(2, 0), ld(0, 1)
    S = base.width

    def mask(a, b, grow):
        d = ImageChops.difference(a, b).convert("L").filter(ImageFilter.GaussianBlur(2))
        d = d.point(lambda p: 255 if p > 14 else 0).filter(ImageFilter.MaxFilter(9))
        return d.filter(ImageFilter.GaussianBlur(grow)).point(lambda p: min(255, p * 3))

    # lips-only mask: a soft ellipse around the strongly changed pixels, so the
    # rest of the face (jaw, cheeks, beard) never changes between frames
    strong = ImageChops.lighter(ImageChops.difference(base, half), ImageChops.difference(base, opn))
    strong = strong.convert("L").filter(ImageFilter.GaussianBlur(2)).point(lambda p: 255 if p > 70 else 0)
    lb = strong.getbbox() or (int(S * .42), int(S * .55), int(S * .6), int(S * .68))
    pad = int(S * 0.02)
    mm = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mm).ellipse((lb[0] - pad, lb[1] - pad, lb[2] + pad, lb[3] + pad), fill=255)
    mm = mm.filter(ImageFilter.GaussianBlur(pad * 0.6))
    em = mask(base, blink, 8)
    bb = mm.getbbox() or (int(S * .35), int(S * .55), int(S * .65), int(S * .75))
    # mouth centre + region used for rounding/spreading and jaw drop
    mx, my = (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2
    mw, mh = bb[2] - bb[0], bb[3] - bb[1]
    return dict(S=S, base=base, half=half, open=opn, blink=blink, mm=mm, em=em,
                mx=mx, my=my, mw=mw, mh=mh)


@lru_cache(maxsize=4)
def _feather_box(w, h, r):
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).ellipse((r, r, w - r, h - r), fill=255)
    return m.filter(ImageFilter.GaussianBlur(r * 0.8))


@lru_cache(maxsize=4)
def _circle(size):
    m = Image.new("L", (size * 2, size * 2), 0)
    ImageDraw.Draw(m).ellipse((0, 0, size * 2 - 1, size * 2 - 1), fill=255)
    return m.resize((size, size), Image.LANCZOS)


# ---- phonemes -----------------------------------------------------------------
# (openness cap, lip shape: <1 rounded, >1 spread)
VOWELS = {"a": (1.0, 1.04), "e": (0.72, 1.10), "i": (0.55, 1.14), "o": (0.82, 0.84), "u": (0.55, 0.76)}
CLOSED = set("mbp")
TEETH = set("fv")


def _strip(ch):
    return unicodedata.normalize("NFD", ch)[0].lower()


def _word_visemes(word):
    out = []
    for ch in word:
        c = _strip(ch)
        if not c.isalpha():
            continue
        if c in VOWELS:
            cap, shape = VOWELS[c]
            out.append((cap, shape, 1.7))
        elif c in CLOSED:
            out.append((0.0, 1.0, 0.8))
        elif c in TEETH:
            out.append((0.22, 1.02, 0.8))
        elif c in "wy":
            out.append((0.35, 0.86 if c == "w" else 1.08, 0.8))
        elif c == "h":
            continue
        else:
            out.append((0.38, 1.0, 0.7))
    return out


def phoneme_track(boundaries, n, fps):
    """(cap, shape) per frame from Edge TTS word boundaries; None where unknown."""
    track = [None] * n
    for b in boundaries or []:
        word = b.get("text", "")
        vis = _word_visemes(word)
        if not vis:
            continue
        st, du = float(b.get("offset", 0)), float(b.get("duration", 0))
        if du <= 0:
            continue
        tot = sum(w for _, _, w in vis)
        t = st
        for cap, shape, w in vis:
            d = du * w / tot
            for i in range(int(t * fps), min(n, int(math.ceil((t + d) * fps)))):
                if i >= 0:
                    track[i] = (cap, shape)
            t += d
    return track


# ---- audio --------------------------------------------------------------------
def loudness(path, n, fps):
    try:
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "s16le", "-ac", "1",
                              "-ar", "16000", "-"], capture_output=True, check=True).stdout
        pcm = array.array("h")
        pcm.frombytes(raw[: len(raw) // 2 * 2])
    except Exception:
        return [0.0] * n
    win = 16000 / fps
    rms = []
    for i in range(n):
        seg = pcm[int(i * win): int((i + 1) * win)]
        rms.append(math.sqrt(sum(x * x for x in seg) / len(seg)) if len(seg) else 0.0)
    ref = sorted(rms)[int(len(rms) * 0.92)] if rms else 1.0
    return [min(1.3, v / (ref or 1.0)) for v in rms]


# ---- frame composition -------------------------------------------------------
def _mouth_frame(k, o):
    """Full sprite with the mouth blended to openness o (0..1)."""
    if o <= 0.02:
        return k["base"]
    if o < 0.5:
        a, b, t = k["base"], k["half"], o / 0.5
    else:
        a, b, t = k["half"], k["open"], (o - 0.5) / 0.5
    t = min(1.0, max(0.0, (t - 0.5) * 1.8 + 0.5))   # short in-between, no double lips
    mix = Image.blend(a, b, t)
    return Image.composite(mix, k["base"], k["mm"])


def _shape_and_jaw(img, k, shape, o):
    S = k["S"]
    out = img
    # lip rounding / spreading: resize the mouth area horizontally around its centre
    if abs(shape - 1.0) > 0.01:
        bw, bh = int(k["mw"] * 1.7), int(k["mh"] * 1.5)
        x0, y0 = int(k["mx"] - bw / 2), int(k["my"] - bh / 2)
        reg = out.crop((x0, y0, x0 + bw, y0 + bh))
        nw = max(8, int(bw * shape))
        reg2 = reg.resize((nw, bh), Image.BICUBIC)
        canvas = reg.copy()
        canvas.paste(reg2.crop((max(0, (nw - bw) // 2), 0, max(0, (nw - bw) // 2) + min(bw, nw), bh)),
                     (max(0, (bw - nw) // 2), 0))
        out = out.copy()
        out.paste(canvas, (x0, y0), _feather_box(bw, bh, max(6, bh // 6)))
    # jaw drop: stretch the area from the mouth to below the chin
    if o > 0.05:
        jw, jh = int(k["mw"] * 2.4), int(k["mh"] * 2.6)
        x0, y0 = int(k["mx"] - jw / 2), int(k["my"] - k["mh"] * 0.1)
        reg = out.crop((x0, y0, x0 + jw, y0 + jh))
        drop = int(S * 0.018 * o)
        st = reg.resize((jw, jh + drop), Image.BICUBIC).crop((0, 0, jw, jh))
        out = out.copy() if out is img else out
        out.paste(st, (x0, y0), _feather_box(jw, jh, max(8, jh // 5)))
    return out


def render_track(host, active, audio_path, duration, boundaries, fps, size, out_path, seed=0):
    """Render one host for one turn to an alpha .mov (qtrle). Returns path."""
    k = _kit(host)
    n = max(1, int(round(duration * fps)))
    rnd = random.Random(seed * 7919 + (11 if host == "Host1" else 23))

    if active:
        loud = loudness(audio_path, n, fps)
        ph = phoneme_track(boundaries, n, fps)
    else:
        loud, ph = [0.0] * n, [None] * n

    # blinks: smooth 5-frame curve
    blink = [0.0] * n
    t = rnd.uniform(0.5, 2.2)
    curve = (0.45, 1.0, 1.0, 0.55, 0.15)
    while int(t * fps) < n:
        i = int(t * fps)
        for j, v in enumerate(curve):
            if i + j < n:
                blink[i + j] = max(blink[i + j], v)
        t += rnd.uniform(2.2, 5.0)

    ph1, ph2 = rnd.uniform(0, 6.3), rnd.uniform(0, 6.3)
    proc = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{size}x{size}",
         "-r", str(fps), "-i", "-", "-c:v", "qtrle", str(out_path)],
        stdin=subprocess.PIPE)
    env, op, shp = 0.0, 0.0, 1.0
    circle = _circle(size)
    dim = None if active else Image.new("RGB", (size, size), DIM_COLOR)
    last_key, last_bytes = None, None
    try:
        for i in range(n):
            x = loud[i]
            env = env + (0.7 if x > env else 0.3) * (x - env)       # attack / release
            p = ph[i]
            cap, target_shape = (p if p else (1.0, 1.0))
            target = max(0.0, min(1.0, (env - 0.10) / 0.75)) * cap
            if p is None and env < 0.12:
                target = 0.0
            op = op + 0.55 * (target - op)
            shp = shp + 0.45 * ((target_shape if op > 0.12 else 1.0) - shp)
            tt = i / fps
            if active:
                ang = 1.1 * math.sin(tt * 2 * math.pi / 3.3 + ph1) + 0.5 * env * math.sin(tt * 2 * math.pi / 1.3 + ph2)
                dy = -0.006 * op
            else:
                ang = 0.8 * math.sin(tt * 2 * math.pi / 6.5 + ph1)
                dy = 0.0
            key = (round(op, 2), round(blink[i], 2))
            if key == last_key:
                proc.stdin.write(last_bytes)
                continue
            img = _mouth_frame(k, op)
            if blink[i] > 0.02:
                img = Image.composite(Image.blend(img, k["blink"], blink[i]), img, k["em"])
            fr = img.resize((size, size), Image.LANCZOS)   # face itself never moves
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
