"""Illustrated podcast hosts (pure Pillow) with lip-sync poses.

portrait(host, mouth, blink, tilt, size, dim) draws a head-and-shoulders
host in headphones behind a studio mic, inside a circle:
  mouth 0..3  closed smile -> wide open (driven by audio loudness)
  blink       eyes closed
  tilt -1/0/1 small head sway
Everything is drawn at 4x and downsampled for smooth edges.
"""
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

HOSTS = {
    "Host1": dict(kind="f", skin=(246, 200, 168), hair=(92, 48, 32), hair_hi=(150, 86, 58),
                  top=(240, 84, 102), under=(255, 244, 236), iris=(104, 64, 40),
                  lips=(214, 92, 108), bg=((255, 214, 120), (246, 160, 70))),
    "Host2": dict(kind="m", skin=(206, 150, 112), hair=(40, 28, 24), hair_hi=(82, 60, 48),
                  top=(62, 110, 214), under=(236, 240, 250), iris=(70, 46, 30),
                  lips=(160, 84, 80), bg=((140, 232, 214), (64, 170, 170))),
}

HEADPHONE = (38, 36, 54)
HEADPHONE_PAD = (66, 64, 88)


def _mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _soft(layer, r):
    return layer.filter(ImageFilter.GaussianBlur(r))


ASSETS = Path(__file__).parent / "assets" / "hosts"


@lru_cache(maxsize=32)
def _sprite(host, m, b):
    f = ASSETS / f"{host}_m{m}_b{b}.png"
    return Image.open(f).convert("RGB") if f.exists() else None


@lru_cache(maxsize=128)
def portrait(host, mouth=0, blink=False, tilt=0, size=280, dim=False, accent=(255, 197, 61)):
    """AI-rendered 3D host sprite (assets/hosts) with lip-sync pose.

    Falls back to the drawn host when the sprite files are missing.
    """
    m = {0: 0, 1: 1, 2: 2, 3: 2}.get(int(mouth), 0)
    spr = _sprite(host, m, 1 if blink else 0)
    if spr is None:
        return drawn_portrait(host, mouth, blink, tilt, size, dim, accent)
    S = size * 2
    zoom = 1.06 + (0.012 if mouth >= 3 else 0.0)        # tiny lift on loud syllables
    big = spr.resize((int(S * zoom), int(S * zoom)), Image.LANCZOS)
    if tilt:
        big = big.rotate(-1.6 * tilt, resample=Image.BICUBIC, center=(big.width / 2, big.height * 0.9))
    ox = (big.width - S) // 2
    oy = (big.height - S) // 2 + (int(S * 0.008) if mouth >= 3 else 0)
    im = big.crop((ox, oy, ox + S, oy + S))
    if dim:
        im = Image.blend(im, Image.new("RGB", (S, S), (46, 40, 84)), 0.34)
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, S - 1, S - 1), fill=255)
    res = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    res.paste(im, (0, 0), mask)
    return res.resize((size, size), Image.LANCZOS)


@lru_cache(maxsize=128)
def drawn_portrait(host, mouth=0, blink=False, tilt=0, size=280, dim=False, accent=(255, 197, 61)):
    p = HOSTS[host]
    S = size * 4
    U = lambda *v: [x * S for x in v]  # unit -> px
    skin, hair = p["skin"], p["hair"]
    shade = _mix(skin, (120, 50, 40), 0.25)
    deep = _mix(skin, (70, 25, 20), 0.45)

    # ---- backdrop: radial gradient --------------------------------------
    bg = Image.new("RGB", (S, S), p["bg"][1])
    bd = ImageDraw.Draw(bg)
    for i in range(40, 0, -1):
        t = i / 40
        r = 0.75 * t
        bd.ellipse(U(0.5 - r, 0.38 - r, 0.5 + r, 0.38 + r), fill=_mix(p["bg"][0], p["bg"][1], t))
    out = bg.convert("RGBA")

    # ---- character layer (rotates with tilt) ----------------------------
    ch = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(ch)
    bob = -0.006 * mouth  # head lifts a touch when speaking loudly
    hy = lambda y: y + bob

    # body
    d.ellipse(U(0.08, 0.71, 0.92, 1.36), fill=p["top"])
    if p["kind"] == "f":
        # cardigan + tee
        d.polygon([tuple(U(0.40, 0.71)), tuple(U(0.60, 0.71)), tuple(U(0.56, 0.95)), tuple(U(0.44, 0.95))], fill=p["under"])
        d.line(U(0.40, 0.72, 0.45, 0.95), fill=_mix(p["top"], (0, 0, 0), 0.2), width=int(S * 0.012))
        d.line(U(0.60, 0.72, 0.55, 0.95), fill=_mix(p["top"], (0, 0, 0), 0.2), width=int(S * 0.012))
    else:
        # shirt with collar + buttons
        d.polygon([tuple(U(0.42, 0.72)), tuple(U(0.5, 0.81)), tuple(U(0.58, 0.72))], fill=p["under"])
        col = _mix(p["top"], (255, 255, 255), 0.25)
        d.polygon([tuple(U(0.40, 0.70)), tuple(U(0.5, 0.81)), tuple(U(0.37, 0.79))], fill=col)
        d.polygon([tuple(U(0.60, 0.70)), tuple(U(0.5, 0.81)), tuple(U(0.63, 0.79))], fill=col)
        for y in (0.90, 0.96):
            d.ellipse(U(0.493, y, 0.507, y + 0.014), fill=_mix(p["top"], (0, 0, 0), 0.3))

    # long hair behind (f)
    if p["kind"] == "f":
        d.rounded_rectangle(U(0.27, hy(0.22), 0.73, hy(0.84)), radius=S * 0.16, fill=hair)
        for x in (0.28, 0.36, 0.64, 0.72):
            d.ellipse(U(x - 0.06, hy(0.74), x + 0.06, hy(0.88)), fill=hair)

    # neck + chin shadow
    d.rounded_rectangle(U(0.44, hy(0.58), 0.56, 0.75), radius=S * 0.04, fill=shade)
    d.ellipse(U(0.43, 0.71, 0.57, 0.77), fill=shade)

    # head
    if p["kind"] == "f":
        d.ellipse(U(0.33, hy(0.235), 0.67, hy(0.675)), fill=skin)
    else:
        d.rounded_rectangle(U(0.325, hy(0.245), 0.675, hy(0.64)), radius=S * 0.15, fill=skin)
        d.ellipse(U(0.345, hy(0.42), 0.655, hy(0.69)), fill=skin)

    # beard (m) under mouth
    if p["kind"] == "m":
        beard = _mix(hair, skin, 0.30)
        d.chord(U(0.335, hy(0.40), 0.665, hy(0.695)), 8, 172, fill=beard)
        d.ellipse(U(0.425, hy(0.535), 0.575, hy(0.645)), fill=skin)  # lip area
        d.chord(U(0.425, hy(0.535), 0.575, hy(0.645)), 20, 160, fill=beard)

    # cheeks
    bl = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    bld = ImageDraw.Draw(bl)
    for cx in (0.395, 0.605):
        bld.ellipse(U(cx - 0.04, hy(0.515), cx + 0.04, hy(0.56)), fill=(240, 110, 110, 85))
    ch.alpha_composite(_soft(bl, S * 0.012))
    d = ImageDraw.Draw(ch)

    # eyes
    ey = hy(0.465)
    for cx, side in ((0.425, -1), (0.575, 1)):
        if blink:
            d.arc(U(cx - 0.034, ey - 0.03, cx + 0.034, ey + 0.012), 20, 160, fill=deep, width=int(S * 0.009))
        else:
            d.ellipse(U(cx - 0.032, ey - 0.024, cx + 0.032, ey + 0.024), fill=(255, 255, 255))
            d.ellipse(U(cx - 0.019, ey - 0.02, cx + 0.019, ey + 0.018), fill=p["iris"])
            d.ellipse(U(cx - 0.009, ey - 0.011, cx + 0.009, ey + 0.007), fill=(20, 14, 16))
            d.ellipse(U(cx - 0.003 + 0.006, ey - 0.014, cx + 0.009, ey - 0.005), fill=(255, 255, 255))
            # upper lid line
            d.arc(U(cx - 0.035, ey - 0.026, cx + 0.035, ey + 0.03), 195, 345, fill=(40, 24, 24), width=int(S * 0.008))
            if p["kind"] == "f":
                ox = cx + side * 0.033
                d.line(U(ox, ey - 0.006, ox + side * 0.014, ey - 0.02), fill=(40, 24, 24), width=int(S * 0.006))
                d.line(U(ox - side * 0.006, ey - 0.016, ox + side * 0.006, ey - 0.03), fill=(40, 24, 24), width=int(S * 0.005))

    # brows (raise on loud syllables)
    lift = 0.008 if mouth >= 3 else (0.004 if mouth == 2 else 0)
    bw = 0.012 if p["kind"] == "m" else 0.009
    browc = _mix(hair, (0, 0, 0), 0.15)
    for cx, side in ((0.425, -1), (0.575, 1)):
        by = ey - 0.055 - lift
        d.line(U(cx - 0.036, by + 0.006 * (1 if side < 0 else -0) + 0.004, cx, by - 0.003, ), fill=browc, width=int(S * bw))
        d.line(U(cx, by - 0.003, cx + 0.036, by + 0.004), fill=browc, width=int(S * bw))

    # glasses (m)
    if p["kind"] == "m":
        gc = (28, 28, 40)
        lens = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        ld = ImageDraw.Draw(lens)
        for cx in (0.425, 0.575):
            ld.rounded_rectangle(U(cx - 0.05, ey - 0.04, cx + 0.05, ey + 0.036), radius=S * 0.02, fill=(200, 230, 255, 40))
        ch.alpha_composite(lens)
        d = ImageDraw.Draw(ch)
        for cx in (0.425, 0.575):
            d.rounded_rectangle(U(cx - 0.05, ey - 0.04, cx + 0.05, ey + 0.036), radius=S * 0.02, outline=gc, width=int(S * 0.009))
        d.line(U(0.475, ey - 0.012, 0.525, ey - 0.012), fill=gc, width=int(S * 0.008))

    # nose
    d.arc(U(0.478, hy(0.49), 0.522, hy(0.54)), 30, 150, fill=deep, width=int(S * 0.008))
    d.ellipse(U(0.49, hy(0.505), 0.51, hy(0.528)), fill=_mix(skin, (255, 255, 255), 0.25))

    # mustache (m)
    if p["kind"] == "m":
        mc = _mix(hair, skin, 0.15)
        d.chord(U(0.445, hy(0.548), 0.555, hy(0.59)), 180, 360, fill=mc)

    # mouth
    my = hy(0.592)
    lips = p["lips"]
    dark = (92, 26, 38)
    if mouth == 0:
        d.arc(U(0.455, my - 0.03, 0.545, my + 0.018), 25, 155, fill=lips, width=int(S * 0.011))
    else:
        h = {1: 0.026, 2: 0.044, 3: 0.06}[mouth]
        w = {1: 0.036, 2: 0.046, 3: 0.042}[mouth]
        box = U(0.5 - w, my - 0.012, 0.5 + w, my - 0.012 + h)
        d.rounded_rectangle(box, radius=S * min(w, h) * 0.9, fill=dark)
        # teeth
        d.rounded_rectangle(U(0.5 - w * 0.75, my - 0.011, 0.5 + w * 0.75, my - 0.011 + min(0.012, h * 0.4)),
                            radius=S * 0.004, fill=(250, 250, 250))
        if mouth >= 2:
            d.ellipse(U(0.5 - w * 0.6, my - 0.012 + h * 0.55, 0.5 + w * 0.6, my - 0.012 + h * 1.05), fill=(226, 100, 112))
        d.rounded_rectangle(box, radius=S * min(w, h) * 0.9, outline=lips, width=int(S * 0.008))

    # earrings (f)
    if p["kind"] == "f":
        for x in (0.335, 0.665):
            d.ellipse(U(x - 0.012, hy(0.55), x + 0.012, hy(0.575)), fill=(255, 214, 96))

    # front hair
    if p["kind"] == "f":
        d.chord(U(0.31, hy(0.19), 0.69, hy(0.52)), 180, 360, fill=hair)
        # side-swept fringe: part at x=0.42, sweeping down to the right temple
        pts = [(0.30, hy(0.25)), (0.70, hy(0.25)), (0.685, hy(0.42))]
        for i in range(21):
            x = 0.67 - i * (0.67 - 0.42) / 20
            t = (x - 0.42) / 0.25
            pts.append((x, hy(0.325 + 0.075 * t ** 1.6)))
        for i in range(11):
            x = 0.42 - i * (0.42 - 0.325) / 10
            t = (0.42 - x) / 0.095
            pts.append((x, hy(0.325 + 0.085 * t ** 1.4)))
        d.polygon([tuple(U(*q)) for q in pts], fill=hair)
        d.chord(U(0.315, hy(0.30), 0.38, hy(0.56)), 90, 270, fill=hair)        # left side lock
        d.chord(U(0.62, hy(0.30), 0.685, hy(0.56)), 270, 450, fill=hair)       # right side lock
        d.arc(U(0.44, hy(0.20), 0.80, hy(0.46)), 200, 250, fill=p["hair_hi"], width=int(S * 0.011))
        d.arc(U(0.34, hy(0.21), 0.50, hy(0.40)), 210, 280, fill=p["hair_hi"], width=int(S * 0.009))
    else:
        d.chord(U(0.315, hy(0.2), 0.685, hy(0.50)), 180, 360, fill=hair)
        d.ellipse(U(0.37, hy(0.31), 0.63, hy(0.395)), fill=skin)              # curved hairline
        d.ellipse(U(0.36, hy(0.155), 0.60, hy(0.29)), fill=hair)              # quiff
        d.ellipse(U(0.50, hy(0.17), 0.66, hy(0.30)), fill=hair)
        d.rectangle(U(0.318, hy(0.33), 0.345, hy(0.47)), fill=hair)           # sideburns
        d.rectangle(U(0.655, hy(0.33), 0.682, hy(0.47)), fill=hair)
        d.arc(U(0.38, hy(0.17), 0.58, hy(0.30)), 200, 300, fill=p["hair_hi"], width=int(S * 0.01))

    # headphones
    d.arc(U(0.285, hy(0.135), 0.715, hy(0.62)), 188, 352, fill=HEADPHONE, width=int(S * 0.034))
    for x in (0.275, 0.645):
        d.rounded_rectangle(U(x, hy(0.385), x + 0.08, hy(0.56)), radius=S * 0.032, fill=HEADPHONE)
        d.rounded_rectangle(U(x + 0.014, hy(0.40), x + 0.066, hy(0.545)), radius=S * 0.022, fill=HEADPHONE_PAD)
    d.ellipse(U(0.66, hy(0.45), 0.71, hy(0.495)), fill=accent)

    ch = ch.crop(tuple(int(v) for v in U(0.1, 0.10, 0.9, 0.90))).resize((S, S), Image.BICUBIC)  # zoom 1.25
    if tilt:
        ch = ch.rotate(-3.2 * tilt, resample=Image.BICUBIC, center=(S * 0.5, S * 0.85))
    out.alpha_composite(ch)

    # ---- studio mic in front (does not sway) -----------------------------
    d = ImageDraw.Draw(out)
    d.line(U(0.73, 0.98, 0.80, 1.05), fill=(30, 30, 42), width=int(S * 0.03))
    d.rounded_rectangle(U(0.665, 0.79, 0.785, 0.99), radius=S * 0.06, fill=(46, 46, 62))
    for y in (0.83, 0.87, 0.91, 0.95):
        d.line(U(0.68, y, 0.77, y), fill=(76, 76, 98), width=int(S * 0.006))
    d.rounded_rectangle(U(0.655, 0.905, 0.795, 0.93), radius=S * 0.012, fill=accent)

    # ---- dim (listener) --------------------------------------------------
    if dim:
        rgb = Image.blend(out.convert("RGB"), Image.new("RGB", (S, S), (46, 40, 84)), 0.36)
        out = rgb.convert("RGBA")

    # ---- circle crop ------------------------------------------------------
    m = Image.new("L", (S, S), 0)
    ImageDraw.Draw(m).ellipse((0, 0, S - 1, S - 1), fill=255)
    res = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    res.paste(out, (0, 0), m)
    return res.resize((size, size), Image.LANCZOS)
