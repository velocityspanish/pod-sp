"""Studio-style visuals for the Velocity podcast videos.

Everything is drawn with Pillow (no art assets): a warm studio backdrop,
two illustrated hosts wearing headphones (the speaker is lit, mouth moves
word by word), a glass caption card with per-word karaoke, a live audio
waveform strip (overlaid by ffmpeg) and an episode progress bar.

Static layers (background, avatars) are cached, so each karaoke step only
composes a few images and draws text.
"""
import math
import podcast_text as _tx
import random
import re
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1920, 1080
FONTS_DIR = Path(__file__).parent / "fonts"

# ---- per-language settings (rollout edits only this block) ----------------
LANG = {
    "brand": "VELOCITY SPANISH",
    "language": "Spanish",
    "native_label": "ESPAÑOL",
    "level": "A2",
    "speaking": "hablando",
    "listening": "escucha",
    "host1": "MARÍA",
    "host2": "CARLOS",
    "site": "velocityspanish.com",
    "flag": [(198, 11, 30), (255, 196, 0), (255, 196, 0), (198, 11, 30)],  # horizontal bands
    "accent": (255, 197, 61),   # gold
    "accent2": (240, 72, 92),   # coral red
    "rtl": False,
    # target-language text handling
    "text_keys": ["spanish", "target"],
    "translit_key": None,
    "script_font": None,     # file in fonts/ for the native script (None = Nunito)
    "shape": False,          # HarfBuzz shaping (Indic, Thai, Arabic, Hebrew)
    "spaced": True,          # words separated by spaces (False: CJK, Thai)
    "lang_tag": "es",
}


def _load_style():
    import json
    p = Path(__file__).parent / "podcast_style.json"
    if not p.exists():
        return
    cfg = json.loads(p.read_text(encoding="utf-8"))
    for k, v in cfg.items():
        if k in ("accent", "accent2"):
            v = tuple(v)
        LANG[k] = v


_load_style()

# Waveform strip (ffmpeg overlays the live audio wave here)
WAVE_BOX = (560, 878, 1360, 958)

# ---- episode context (set once per run) ------------------------------------
_EP = {"topic": "", "topic_en": "", "total": 150}


def set_episode(topic, topic_en="", total_turns=150):
    _EP.update(topic=topic or "", topic_en=topic_en or "", total=max(1, int(total_turns)))


# ---- fonts ------------------------------------------------------------------
_WEIGHTS = {"Regular": 400, "Medium": 500, "SemiBold": 600, "Bold": 700,
            "ExtraBold": 800, "Black": 900}

@lru_cache(maxsize=64)
def font(size, weight="Bold", italic=False):
    name = "Nunito-Italic-Variable.ttf" if italic else "Nunito-Variable.ttf"
    p = FONTS_DIR / name
    try:
        f = ImageFont.truetype(str(p), size)
        try:
            f.set_variation_by_axes([_WEIGHTS.get(weight, 700)])
        except Exception:
            pass
        return f
    except Exception:
        for alt in ("DejaVuSans-Bold.ttf" if weight in ("Bold", "ExtraBold", "Black") else "DejaVuSans.ttf",):
            try:
                return ImageFont.truetype(str(FONTS_DIR / alt), size)
            except Exception:
                pass
    return ImageFont.load_default()


def _mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


# ---- background -------------------------------------------------------------
@lru_cache(maxsize=1)
def background():
    acc, acc2 = LANG["accent"], LANG["accent2"]
    top, bot = (28, 18, 52), (10, 9, 26)
    grad = Image.new("RGB", (1, H))
    for y in range(H):
        grad.putpixel((0, y), _mix(top, bot, y / (H - 1)))
    img = grad.resize((W, H)).convert("RGBA")

    # soft studio lights
    glow = Image.new("RGBA", (W // 4, H // 4), (0, 0, 0, 0))
    g = ImageDraw.Draw(glow)
    g.ellipse((-90, -70, 190, 170), fill=acc2 + (120,))
    g.ellipse((W // 4 - 170, H // 4 - 150, W // 4 + 90, H // 4 + 80), fill=acc + (90,))
    g.ellipse((W // 8 - 80, H // 8 - 40, W // 8 + 80, H // 8 + 70), fill=(110, 80, 220, 70))
    glow = glow.filter(ImageFilter.GaussianBlur(38)).resize((W, H), Image.BICUBIC)
    img = Image.alpha_composite(img, glow)

    # bokeh dots
    rnd = random.Random(7)
    bok = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    b = ImageDraw.Draw(bok)
    for _ in range(46):
        x, y = rnd.randint(0, W), rnd.randint(0, H)
        r = rnd.randint(6, 34)
        c = rnd.choice([acc, acc2, (150, 130, 255), (255, 255, 255)])
        b.ellipse((x - r, y - r, x + r, y + r), fill=c + (rnd.randint(10, 34),))
    bok = bok.filter(ImageFilter.GaussianBlur(6))
    img = Image.alpha_composite(img, bok)

    # subtle sound-panel stripes at the floor
    st = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    s = ImageDraw.Draw(st)
    for x in range(0, W, 24):
        s.line((x, 1000, x, H), fill=(255, 255, 255, 6), width=2)
    img = Image.alpha_composite(img, st)

    # vignette
    vig = Image.new("L", (W // 8, H // 8), 0)
    v = ImageDraw.Draw(vig)
    v.ellipse((-30, -25, W // 8 + 30, H // 8 + 25), fill=255)
    vig = vig.filter(ImageFilter.GaussianBlur(14)).resize((W, H), Image.BICUBIC)
    dark = Image.new("RGBA", (W, H), (4, 3, 12, 255))
    img = Image.composite(img, dark, vig.point(lambda p: 90 + p * 165 // 255))

    img = img.convert("RGB")
    _draw_static_chrome(img)
    return img


@lru_cache(maxsize=8)
def _flag(size):
    fp = Path(__file__).parent / "assets" / "flag.png"
    if fp.exists():
        src = Image.open(fp).convert("RGB")
        side = min(src.size)
        sq = src.crop(((src.width - side) // 2, (src.height - side) // 2,
                       (src.width + side) // 2, (src.height + side) // 2)).resize((size, size), Image.LANCZOS)
        m = Image.new("L", (size * 4, size * 4), 0)
        ImageDraw.Draw(m).ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
        out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        out.paste(sq, (0, 0), m.resize((size, size), Image.LANCZOS))
        ImageDraw.Draw(out).ellipse((0, 0, size - 1, size - 1), outline=(255, 255, 255, 200),
                                    width=max(2, size // 22))
        return out
    return _band_flag(size)


def _band_flag(size):
    bands = LANG["flag"]
    f = Image.new("RGBA", (size, size))
    d = ImageDraw.Draw(f)
    n = len(bands)
    for i, c in enumerate(bands):
        d.rectangle((0, i * size // n, size, (i + 1) * size // n), fill=c + (255,))
    m = Image.new("L", (size, size), 0)
    ImageDraw.Draw(m).ellipse((0, 0, size - 1, size - 1), fill=255)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(f, (0, 0), m)
    ring = ImageDraw.Draw(out)
    ring.ellipse((0, 0, size - 1, size - 1), outline=(255, 255, 255, 200), width=max(2, size // 22))
    return out


def comp(img, layer, pos=(0, 0)):
    """Alpha-blend an RGBA layer onto an RGB image."""
    img.paste(layer, (int(pos[0]), int(pos[1])), layer)


def draw(img):
    return ImageDraw.Draw(img, "RGBA")


def _glass(img, box, radius=36, fill=(255, 255, 255, 18), outline=(255, 255, 255, 40), blur=True):
    x0, y0, x1, y1 = box
    if blur:
        region = img.crop(box).filter(ImageFilter.GaussianBlur(18))
        m = Image.new("L", region.size, 0)
        ImageDraw.Draw(m).rounded_rectangle((0, 0, x1 - x0 - 1, y1 - y0 - 1), radius, fill=255)
        img.paste(region, (x0, y0), m)
    draw(img).rounded_rectangle(box, radius, fill=fill, outline=outline, width=2)


def _mic_logo(size, acc, acc2):
    s = size * 4
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    # gradient tile
    tile = Image.new("RGBA", (s, s))
    td = ImageDraw.Draw(tile)
    for y in range(s):
        td.line((0, y, s, y), fill=_mix(acc2, acc, y / s) + (255,))
    m = Image.new("L", (s, s), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, s - 1, s - 1), s // 4, fill=255)
    im.paste(tile, (0, 0), m)
    c = (30, 18, 40, 255)
    w = s * 0.2
    d.rounded_rectangle((s / 2 - w / 2, s * 0.2, s / 2 + w / 2, s * 0.58), radius=w / 2, fill=c)
    d.arc((s * 0.3, s * 0.32, s * 0.7, s * 0.68), 0, 180, fill=c, width=int(s * 0.055))
    d.line((s / 2, s * 0.68, s / 2, s * 0.8), fill=c, width=int(s * 0.055))
    d.line((s * 0.38, s * 0.8, s * 0.62, s * 0.8), fill=c, width=int(s * 0.055))
    return im.resize((size, size), Image.LANCZOS)


def _draw_static_chrome(img):
    acc, acc2 = LANG["accent"], LANG["accent2"]
    d = draw(img)
    # header
    comp(img, _mic_logo(66, acc, acc2), (60, 34))
    f_brand = font(40, "Black")
    d.text((146, 67), LANG["brand"], font=f_brand, fill=(255, 255, 255), anchor="lm")
    bx = d.textbbox((146, 67), LANG["brand"], font=f_brand, anchor="lm")[2] + 16
    f_pod = font(22, "ExtraBold")
    tw = d.textlength("PODCAST", font=f_pod)
    d.rounded_rectangle((bx, 50, bx + tw + 30, 84), 17, fill=acc)
    d.text((bx + 15 + tw / 2, 67), "PODCAST", font=f_pod, fill=(30, 18, 40), anchor="mm")

    # level + flag, top right
    comp(img, _flag(62), (W - 60 - 62, 36))
    f_lvl = font(22, "ExtraBold")
    lvl = f"{LANG['level']} · {LANG['native_label'].title()}"
    lw = d.textlength(lvl, font=f_lvl)
    x1 = W - 60 - 62 - 18
    _glass(img, (int(x1 - lw - 36), 46, x1, 88), radius=21, blur=False,
           fill=(255, 255, 255, 22), outline=(255, 255, 255, 50))
    d = draw(img)
    d.text((x1 - 18 - lw / 2, 67), lvl, font=f_lvl, fill=(255, 255, 255), anchor="mm")

    # caption card + wave strip
    _glass(img, (440, 196, 1480, 846), radius=44, fill=(255, 255, 255, 16), outline=(255, 255, 255, 46))
    _glass(img, (WAVE_BOX[0] - 30, WAVE_BOX[1] - 12, WAVE_BOX[2] + 30, WAVE_BOX[3] + 12), radius=30,
           fill=(8, 6, 22, 120), outline=(255, 255, 255, 30), blur=False)
    d = draw(img)
    # card labels
    f_lab = font(20, "ExtraBold")
    _label(d, 500, 236, LANG["native_label"], acc)
    d.line((500, 618, 1420, 618), fill=(255, 255, 255, 40), width=2)
    _label(d, 500, 652, "ENGLISH", (160, 170, 210))
    # footer site
    d.text((W - 64, H - 34), LANG["site"], font=font(22, "Bold"), fill=(200, 200, 225), anchor="rm")


def _label(d, x, y, text, color):
    f = font(20, "ExtraBold")
    d.ellipse((x, y - 6, x + 12, y + 6), fill=color)
    d.text((x + 22, y), " ".join(text), font=f, fill=color, anchor="lm")


# ---- hosts ------------------------------------------------------------------
import podcast_hosts as _ph

HOST_POS = {"Host1": (240, 470), "Host2": (W - 240, 470)}
SIZE_ACTIVE, SIZE_IDLE = 300, 220
ANIMATED_HOSTS = True   # generator overlays lip-synced host tracks with ffmpeg


# "toon": flat 2D cartoon hosts with a drawn, fully animated mouth (assets/toon)
# "photo": AI 3D render sprites (assets/hosts)
import os as _os
HOST_STYLE = _os.getenv("HOST_STYLE", "toon")
try:
    import podcast_toon as _pt
    if HOST_STYLE == "toon" and not _pt.available():
        HOST_STYLE = "photo"
except Exception:
    HOST_STYLE = "photo"


def avatar(host, mouth_open, size):
    if HOST_STYLE == "toon":
        return _pt.still(host, size)
    return _ph.portrait(host, 2 if mouth_open else 0, False, 0, size, False, LANG["accent"])


def host_track(host, active, levels, fps, cache_dir, seed=0):
    """Write an ffmpeg concat list animating one host for a turn.

    levels: mouth level (0-3) per video frame (ignored for the listener).
    Returns (list_path, x, y) for the overlay.
    """
    rnd = random.Random(seed * 31 + (1 if host == "Host1" else 2))
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    size = SIZE_ACTIVE if active else SIZE_IDLE
    n = len(levels)
    blink = [False] * n
    t = rnd.uniform(0.6, 2.5)
    while True:
        i = int(t * fps)
        if i >= n:
            break
        for k in range(i, min(n, i + 4)):
            blink[k] = True
        t += rnd.uniform(2.4, 5.2)
    phase = rnd.uniform(0, 6.28)
    states = []
    for i in range(n):
        tt = i / fps
        if active:
            sw = math.sin(tt * 2 * math.pi / 2.8 + phase)
            tilt = 1 if sw > 0.55 else (-1 if sw < -0.55 else 0)
            mouth = int(levels[i])
        else:
            sw = math.sin(tt * 2 * math.pi / 5.5 + phase)
            tilt = 1 if sw > 0.8 else (-1 if sw < -0.8 else 0)
            mouth = 0
        states.append((mouth, blink[i], tilt))
    lines, prev, run = [], None, 0
    def flush(st, frames):
        mouth, bl, tilt = st
        f = cache_dir / f"{host}_{size}_{mouth}{int(bl)}{tilt + 1}{int(not active)}.png"
        if not f.exists():
            _ph.portrait(host, mouth, bl, tilt, size, not active, LANG["accent"]).save(f)
        lines.append(f"file '{f.resolve().as_posix()}'\nduration {frames / fps:.5f}")
        return f
    last = None
    for st in states:
        if st == prev:
            run += 1
            continue
        if prev is not None:
            last = flush(prev, run)
        prev, run = st, 1
    if prev is not None:
        last = flush(prev, run)
    if last is not None:
        lines.append(f"file '{last.resolve().as_posix()}'")
    lst = cache_dir / f"track_{seed:04d}_{host}.txt"
    lst.write_text("\n".join(lines) + "\n", encoding="utf-8")
    cx, cy = HOST_POS[host]
    return lst, cx - size // 2, cy - size // 2


@lru_cache(maxsize=8)
def _ring_glow(size, color):
    pad = 60
    g = Image.new("RGBA", (size + pad * 2, size + pad * 2), (0, 0, 0, 0))
    ImageDraw.Draw(g).ellipse((pad - 14, pad - 14, pad + size + 14, pad + size + 14), fill=color + (150,))
    return g.filter(ImageFilter.GaussianBlur(26))


def _host_panel(img, host, cx, cy, active, mouth_open, name):
    acc, acc2 = LANG["accent"], LANG["accent2"]
    size = SIZE_ACTIVE if active else SIZE_IDLE
    if active:
        glow = _ring_glow(size, acc)
        comp(img, glow, (cx - glow.width // 2, cy - glow.height // 2))
    if not ANIMATED_HOSTS:
        av = _ph.portrait(host, 2 if (mouth_open and active) else 0, False, 0, size, not active, acc)
        comp(img, av, (cx - size // 2, cy - size // 2))
    d = draw(img)
    ring = acc if active else (120, 115, 160)
    d.ellipse((cx - size // 2 - 6, cy - size // 2 - 6, cx + size // 2 + 6, cy + size // 2 + 6),
              outline=ring + ((255,) if active else (110,)), width=6 if active else 3)

    # name pill
    f = font(30 if active else 24, "Black")
    ny = cy + size // 2 + 46
    tw = d.textlength(name, font=f)
    if active:
        d.rounded_rectangle((cx - tw / 2 - 26, ny - 26, cx + tw / 2 + 26, ny + 26), 26, fill=acc)
        d.text((cx, ny), name, font=f, fill=(30, 18, 40), anchor="mm")
        # "speaking" with live dot
        f2 = font(22, "Bold")
        sp = LANG["speaking"]
        sw = d.textlength(sp, font=f2)
        sy = ny + 50
        d.ellipse((cx - sw / 2 - 22, sy - 7, cx - sw / 2 - 8, sy + 7), fill=acc2)
        d.text((cx + 8, sy), sp, font=f2, fill=(235, 230, 250), anchor="mm")
    else:
        d.text((cx, ny), name, font=f, fill=(160, 155, 195), anchor="mm")
        d.text((cx, ny + 40), LANG["listening"], font=font(20, "Bold"), fill=(120, 115, 155), anchor="mm")


# ---- karaoke text -----------------------------------------------------------
def _parse_marked(text):
    """Split '**word**' marked karaoke text into [(word, is_current)]."""
    out = []
    for part in re.split(r"(\*\*.*?\*\*)", text or ""):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            out.append((part[2:-2], True))
        else:
            out.extend((w, False) for w in part.split())
    return out


def _layout(d, words, f, max_w, space):
    lines, cur, cw = [], [], 0
    for w, hl in words:
        ww = d.textlength(w, font=f)
        add = ww if not cur else ww + space
        if cur and cw + add > max_w:
            lines.append((cur, cw))
            cur, cw = [(w, hl, ww)], ww
        else:
            cur.append((w, hl, ww))
            cw += add
    if cur:
        lines.append((cur, cw))
    return lines


def _split_wide(ts, toks, max_w):
    """Break tokens wider than the line into characters (scripts without spaces)."""
    out = []
    for t in toks:
        if ts.width(t) > max_w and len(t) > 1:
            out.extend(list(t))
        else:
            out.append(t)
    return out


def _layout_tokens(ts, toks, max_w, spaced):
    """Greedy wrap -> [(line_tokens_with_index, line_width)]."""
    sp = ts.space() if spaced else 0
    lines, cur, cw = [], [], 0.0
    for i, t in enumerate(toks):
        w = ts.width(t)
        add = w if not cur else w + sp
        if cur and cw + add > max_w:
            lines.append((cur, cw))
            cur, cw = [(i, t, w)], w
        else:
            cur.append((i, t, w))
            cw += add
    if cur:
        lines.append((cur, cw))
    return lines


def _clean_tokens(tokens):
    return [re.sub(r"\*\*", "", t).strip() for t in tokens if re.sub(r"\*\*", "", t).strip()]


def _draw_karaoke(img, tokens, cur, box, accent, max_lines=4):
    """Per-token karaoke with a highlight pill on token `cur` (None = none)."""
    x0, y0, x1, y1 = box
    toks = _clean_tokens(tokens)
    if not toks:
        return
    spaced, rtl = LANG.get("spaced", True), LANG.get("rtl", False)
    max_w = x1 - x0
    for size in (64, 58, 52, 46, 41, 36, 32, 28, 25):
        ts = _tx.Typesetter(LANG, size)
        wt = _split_wide(ts, toks, max_w) if not spaced else toks
        lines = _layout_tokens(ts, wt, max_w, spaced)
        lh = ts.line_h
        if len(lines) * lh <= (y1 - y0) and len(lines) <= max_lines:
            break
    # map highlight index through character splitting
    if wt is not toks and cur is not None:
        idx, pos = [], 0
        for j, t in enumerate(toks):
            n = len(t) if (ts.width(t) > max_w and len(t) > 1) else 1
            idx.extend([j] * n)
        cur_set = {i for i, j in enumerate(idx) if j == cur}
    else:
        cur_set = {cur} if cur is not None else set()
    sp = ts.space() if spaced else 0
    total = len(lines) * lh
    y = y0 + ((y1 - y0) - total) // 2
    first_cur = min(cur_set) if cur_set else None
    hl = Image.new("RGBA", img.size, (0, 0, 0, 0))
    hd = ImageDraw.Draw(hl)
    placed = []
    for line, lw in lines:
        x = x0 + (max_w - lw) / 2
        base = y + lh / 2 + size * 0.34
        order = line[::-1] if rtl else line
        for i, t, w in order:
            if i in cur_set:
                pad = size * 0.2
                hd.rounded_rectangle((x - pad, base - size * 0.98, x + w + pad, base + size * 0.3),
                                     radius=int(size * 0.3), fill=accent + (255,))
                color = (30, 18, 40)
            elif first_cur is None or i < first_cur:
                color = (255, 255, 255)
            else:
                color = (185, 180, 215)
            placed.append((x, base, t, color))
            x += w + sp
        y += lh
    if cur_set:
        sh = hl.getchannel("A").filter(ImageFilter.GaussianBlur(10))
        shadow = Image.new("RGBA", img.size, accent + (0,))
        shadow.putalpha(sh.point(lambda p: p * 2 // 3))
        comp(img, shadow)
        comp(img, hl)
    for x, base, t, color in placed:
        im, by, _adv = ts.render(t, color)
        comp(img, im, (int(x), int(base - by)))


def _draw_translit(img, text, box):
    x0, y0, x1, y1 = box
    text = re.sub(r"\*\*", "", text or "").strip()
    if not text:
        return
    d = draw(img)
    tf = FONTS_DIR / LANG["translit_font"] if LANG.get("translit_font") else None
    for size in (34, 31, 28, 25, 22):
        f = _tx.pil_font(str(tf), size, "SemiBold") if tf and tf.exists() else font(size, "Bold", italic=True)
        lines = _layout(d, [(w, False) for w in text.split()], f, x1 - x0, d.textlength(" ", font=f))
        lh = int(size * 1.3)
        if len(lines) * lh <= (y1 - y0):
            break
    lines = lines[: max(1, (y1 - y0) // lh)]
    y = y0 + ((y1 - y0) - len(lines) * lh) // 2
    for line, _lw in lines:
        d.text(((x0 + x1) / 2, y + lh / 2), " ".join(w for w, _, _ in line), font=f,
               fill=(255, 214, 150), anchor="mm")
        y += lh


def _clusters(text):
    """Grapheme-ish clusters: a base character plus its combining marks."""
    import unicodedata
    out = []
    for c in text:
        if c.isspace():
            continue
        if out and (unicodedata.category(c).startswith("M") or c in "\u0e31\u0e33"):
            out[-1] += c
        else:
            out.append(c)
    return out


def _native_line_image(text, size, color, weight="ExtraBold", max_w=None, max_lines=3, stroke=0,
                       stroke_color=(22, 12, 34)):
    """Render a native-language title (wrapped) to an RGBA image."""
    ts = _tx.Typesetter(LANG, size, weight)
    spaced, rtl = LANG.get("spaced", True), LANG.get("rtl", False)
    if spaced:
        toks = text.split()
    elif max_w is None or ts.width(text) <= max_w:
        toks = [text]
    else:
        toks = _clusters(text)
    lines = _layout_tokens(ts, toks, max_w or 10 ** 6, spaced)
    if len(lines) > max_lines:
        return None
    if max_w and len(lines) > 1:   # balance: narrowest width that keeps the line count
        lo, hi = max(ts.width(t) for t in toks), max_w
        while hi - lo > 8:
            mid = (lo + hi) / 2
            if len(_layout_tokens(ts, toks, mid, spaced)) <= len(lines):
                hi = mid
            else:
                lo = mid
        lines = _layout_tokens(ts, toks, hi, spaced)
    sp = ts.space() if spaced else 0
    lh = int(size * (1.32 if LANG.get("shape") or LANG.get("script_font") else 1.12))
    Wd = int(max(lw for _, lw in lines)) + 8
    out = Image.new("RGBA", (Wd, lh * len(lines) + int(size * 0.4)), (0, 0, 0, 0))
    y = 0
    for line, lw in lines:
        x = 0 if not rtl else Wd - 8 - lw
        base = y + size * 0.95
        for i, t, w in (line[::-1] if rtl else line):
            im, by, _ = ts.render(t, color)
            if stroke:
                im, pad = _tx.outlined(im, stroke, stroke_color)
                out.alpha_composite(im, (max(0, int(x - pad)), max(0, int(base - by - pad))))
            else:
                out.alpha_composite(im, (int(x), max(0, int(base - by))))
            x += w + sp
        y += lh
    return out


def _draw_english(d, text, box):
    x0, y0, x1, y1 = box
    for size in (40, 36, 32, 28, 25):
        f = font(size, "SemiBold", italic=True)
        words = [(w, False) for w in (text or "").split()]
        lines = _layout(d, words, f, x1 - x0, d.textlength(" ", font=f))
        lh = int(size * 1.35)
        if len(lines) * lh <= (y1 - y0):
            break
    y = y0 + ((y1 - y0) - len(lines) * lh) // 2
    for line, lw in lines:
        d.text(((x0 + x1) / 2, y + lh / 2), " ".join(w for w, _, _ in line), font=f,
               fill=(196, 200, 232), anchor="mm")
        y += lh


# ---- public: one frame ------------------------------------------------------
_CHIP = {}


def _topic_chip():
    t = _EP["topic"]
    if t not in _CHIP:
        img = None
        for size in (26, 24, 22, 20):
            img = _native_line_image(t, size, (255, 255, 255), "Bold", max_w=900, max_lines=1)
            if img is not None:
                break
        _CHIP.clear()
        _CHIP[t] = img
    return _CHIP[t]


def _native_text(turn):
    for k in LANG.get("text_keys", ["target"]):
        if turn.get(k):
            return turn[k]
    return ""


def render_frame(turn, turn_index, word_step=0, english="", tokens=None, cur=None):
    acc, acc2 = LANG["accent"], LANG["accent2"]
    img = background().copy()
    speaker = turn.get("speaker", "Host1")
    talking = (word_step % 2 == 0)

    _host_panel(img, "Host1", 240, 470, speaker == "Host1", talking, LANG["host1"])
    _host_panel(img, "Host2", W - 240, 470, speaker == "Host2", talking, LANG["host2"])

    d = draw(img)
    # topic chip under the header
    if _EP["topic"]:
        chip = _topic_chip()
        if chip is not None:
            cx = W // 2
            d.rounded_rectangle((cx - chip.width / 2 - 30, 116, cx + chip.width / 2 + 30, 164), 24,
                                fill=(255, 255, 255, 26), outline=acc2 + (160,), width=2)
            comp(img, chip, (cx - chip.width // 2, 140 - chip.height // 2))

    if tokens is None:
        raw = _native_text(turn)
        m = re.search(r"\*\*(.+?)\*\*", raw)
        tokens = re.sub(r"\*\*", "", raw).split() if LANG.get("spaced", True) else [re.sub(r"\*\*", "", raw)]
        cur = None
    tr = turn.get(LANG["translit_key"], "") if LANG.get("translit_key") else ""
    if tr and re.sub(r"\*\*", "", tr).strip():
        _draw_karaoke(img, tokens, cur, (500, 262, 1420, 512), acc, max_lines=3)
        _draw_translit(img, tr, (500, 518, 1420, 598))
    else:
        _draw_karaoke(img, tokens, cur, (500, 266, 1420, 598), acc)
    _draw_english(draw(img), english, (500, 676, 1420, 820))

    # progress bar
    d = draw(img)
    total = _EP["total"]
    frac = min(1.0, (turn_index + 1) / total)
    bx0, bx1, by = 64, W - 330, H - 34
    d.rounded_rectangle((bx0, by - 5, bx1, by + 5), 5, fill=(255, 255, 255, 34))
    fx = bx0 + (bx1 - bx0) * frac
    grad = Image.new("RGBA", (max(2, int(fx - bx0)), 10))
    gd = ImageDraw.Draw(grad)
    for x in range(grad.width):
        gd.line((x, 0, x, 10), fill=_mix(acc2, acc, x / max(1, grad.width - 1)) + (255,))
    m = Image.new("L", grad.size, 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, grad.width - 1, 9), 5, fill=255)
    img.paste(grad, (bx0, by - 5), m)
    d = draw(img)
    d.ellipse((fx - 11, by - 11, fx + 11, by + 11), fill=(255, 255, 255), outline=acc, width=4)
    return img


# ---- thumbnail ----------------------------------------------------------------
def _host_still(host, size, talking):
    if HOST_STYLE == "toon":
        return _pt.still(host, size, open_=0.65 if talking else 0.0)
    return avatar(host, talking, size)


def _fit(d, words, weight, max_w, sizes, max_lines):
    for size in sizes:
        f = font(size, weight)
        lines = _layout(d, [(w, False) for w in words], f, max_w, d.textlength(" ", font=f))
        if len(lines) <= max_lines:
            return f, size, lines
    return f, size, lines


def render_thumbnail(path, minutes=15):
    """Mobile-first thumbnail: huge topic, big English line, big hosts."""
    acc, acc2 = LANG["accent"], LANG["accent2"]
    ink = (22, 12, 34)
    img = Image.new("RGB", (W, H))
    d = draw(img)
    for y in range(H):
        d.line((0, y, W, y), fill=_mix((58, 22, 82), (16, 10, 36), y / H))
    glow = Image.new("RGBA", (W // 4, H // 4), (0, 0, 0, 0))
    g = ImageDraw.Draw(glow)
    g.ellipse((260, -60, 560, 200), fill=acc + (150,))
    g.ellipse((-80, 150, 220, 360), fill=acc2 + (150,))
    comp(img, glow.filter(ImageFilter.GaussianBlur(45)).resize((W, H), Image.BICUBIC))

    # hosts, big, right side
    for host, (x, y), talk in (("Host1", (1240, 70), True), ("Host2", (1420, 520), False)):
        size = 470
        glow = _ring_glow(size, acc)
        comp(img, glow, (x + size // 2 - glow.width // 2, y + size // 2 - glow.height // 2))
        comp(img, _host_still(host, size, talk), (x, y))
        draw(img).ellipse((x - 8, y - 8, x + size + 8, y + size + 8), outline=acc, width=12)
    d = draw(img)

    # top pill: flag + LANGUAGE PODCAST
    comp(img, _flag(118), (70, 52))
    pill = f"{LANG['language'].upper()} PODCAST"
    fp = font(74, "Black")
    pw = d.textlength(pill, font=fp)
    d.rounded_rectangle((210, 56, 210 + pw + 70, 166), 55, fill=acc)
    d.text((245, 111), pill, font=fp, fill=ink, anchor="lm")

    # huge topic + English meaning, fitted together above the badges
    topic = _EP["topic"] or LANG["language"]
    en = _EP["topic_en"]
    top_y, bottom_y = 210, H - 178
    plan = None
    for size in (240, 220, 200, 184, 168, 154, 140, 128, 116, 104, 94):
        one_line = LANG.get("shape") and not LANG.get("spaced", True) and size >= 116  # Thai: no safe word breaks
        timg = _native_line_image(topic, size, (255, 255, 255), "Black", max_w=1130, max_lines=1 if one_line else 3,
                                  stroke=max(8, size // 18), stroke_color=ink)
        if timg is None:
            continue
        se = max(56, min(96, int(size * 0.42)))
        fe = font(se, "ExtraBold")
        el = _layout(d, [(w, False) for w in en.split()], fe, 1110, d.textlength(" ", font=fe)) if en else []
        if len(el) > 2:
            continue
        hgt = timg.height + (14 + len(el) * int(se * 1.12) if el else 0)
        if top_y + hgt <= bottom_y:
            plan = (timg, size, fe, se, el, hgt)
            break
    if plan is None:
        timg = _native_line_image(topic, 90, (255, 255, 255), "Black", max_w=1130, max_lines=9,
                                  stroke=6, stroke_color=ink)
        plan = (timg, 90, font(56, "ExtraBold"), 56, [], timg.height)
    timg, size, fe, se, el, hgt = plan
    y = top_y + max(0, (bottom_y - top_y - hgt) // 2)
    tx = 72 if not LANG.get("rtl") else max(72, 72 + 1130 - timg.width)
    comp(img, timg, (tx, y))
    y += timg.height
    d = draw(img)
    if el:
        y += 14
        for line, _lw in el:
            d.text((76, y), " ".join(w for w, _, _ in line), font=fe, fill=acc, anchor="lt",
                   stroke_width=6, stroke_fill=ink)
            y += int(se * 1.12)

    # bottom badges
    fb = font(66, "Black")
    x = 72
    for label, col, fg in ((LANG["level"], acc2, (255, 255, 255)), (f"{minutes} MIN", (255, 255, 255), ink)):
        bw = d.textlength(label, font=fb)
        d.rounded_rectangle((x, H - 150, x + bw + 64, H - 58), 46, fill=col)
        d.text((x + 32 + bw / 2, H - 104), label, font=fb, fill=fg, anchor="mm")
        x += bw + 64 + 24
    img.save(path, quality=92)
    return path
