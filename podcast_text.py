"""Token typesetting for every podcast language.

Each karaoke token (a word, or a chunk for scripts without spaces) is rendered
to its own RGBA image so the layout can place, wrap and highlight it.

  * Latin / Cyrillic / CJK / Georgian / Greek: Pillow
  * complex scripts (Devanagari, Telugu, Thai, Arabic, Hebrew): HarfBuzz
    shaping + FreeType rasterising (uharfbuzz, freetype-py), RTL aware
Tokens made only of Latin characters always use the Latin UI font.
"""
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageFilter, ImageFont

FONTS_DIR = Path(__file__).parent / "fonts"
LATIN_FONT = FONTS_DIR / "Nunito-Variable.ttf"
WEIGHTS = {"Regular": 400, "Medium": 500, "SemiBold": 600, "Bold": 700, "ExtraBold": 800, "Black": 900}


def is_latin(s):
    return all(ord(c) < 0x250 or 0x1E00 <= ord(c) <= 0x1EFF or 0x2000 <= ord(c) <= 0x206F
               or c.isspace() for c in s)


@lru_cache(maxsize=128)
def pil_font(path, size, weight="Bold"):
    f = ImageFont.truetype(str(path), size)
    try:
        f.set_variation_by_axes([WEIGHTS.get(weight, 700)])
    except Exception:
        pass
    return f


# ---- HarfBuzz path -----------------------------------------------------------
@lru_cache(maxsize=8)
def _hb_face(path):
    import uharfbuzz as hb
    import freetype
    blob = hb.Blob.from_file_path(str(path))
    face = hb.Face(blob)
    return face, freetype.Face(str(path))


def _hb_render(text, path, size, color, rtl, lang=None, script=None):
    import uharfbuzz as hb
    face, ft = _hb_face(str(path))
    font = hb.Font(face)
    upem = face.upem
    font.scale = (upem, upem)
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    if rtl:
        buf.direction = "rtl"
    if lang:
        try:
            buf.language = lang
        except Exception:
            pass
    hb.shape(font, buf, {"kern": True, "liga": True})
    k = size / upem
    ft.set_char_size(int(size * 64))
    asc = ft.size.ascender / 64.0
    desc = -ft.size.descender / 64.0
    pen = 0.0
    glyphs = []
    for info, pos in zip(buf.glyph_infos, buf.glyph_positions):
        ft.load_glyph(info.codepoint, 4)  # FT_LOAD_RENDER (default target)
        g = ft.glyph
        bm = g.bitmap
        x = pen + pos.x_offset * k + g.bitmap_left
        y = asc - pos.y_offset * k - g.bitmap_top
        if bm.width and bm.rows:
            img = Image.frombytes("L", (bm.width, bm.rows), bytes(bm.buffer)) if bm.pitch == bm.width else \
                Image.frombytes("L", (bm.width, bm.rows), bytes(
                    b for r in range(bm.rows) for b in bm.buffer[r * bm.pitch: r * bm.pitch + bm.width]))
            glyphs.append((x, y, img))
        pen += pos.x_advance * k
    minx = min([0.0] + [x for x, _, _ in glyphs])
    maxx = max([pen] + [x + im.width for x, _, im in glyphs])
    miny = min([0.0] + [y for _, y, _ in glyphs])
    maxy = max([asc + desc] + [y + im.height for _, y, im in glyphs])
    W, H = int(maxx - minx) + 2, int(maxy - miny) + 2
    alpha = Image.new("L", (W, H), 0)
    for x, y, im in glyphs:
        alpha = ImageChops.lighter(alpha, _placed(im, int(round(x - minx)), int(round(y - miny)), W, H))
    out = Image.new("RGBA", (W, H), tuple(color) + (0,))
    out.putalpha(alpha)
    # baseline offset inside the image, advance width
    return out, asc - miny, pen, -minx


def _placed(im, x, y, W, H):
    c = Image.new("L", (W, H), 0)
    c.paste(im, (x, y))
    return c


# ---- public typesetter -------------------------------------------------------
class Typesetter:
    """Measures and renders tokens of the target language at one size."""

    def __init__(self, cfg, size, weight="ExtraBold"):
        self.size = size
        self.weight = weight
        self.script_font = FONTS_DIR / cfg["script_font"] if cfg.get("script_font") else LATIN_FONT
        if not self.script_font.exists():
            self.script_font = LATIN_FONT
        self.shape = bool(cfg.get("shape"))
        self.rtl = bool(cfg.get("rtl"))
        self.lang = cfg.get("lang_tag")
        self.latin = pil_font(str(LATIN_FONT), size, weight)
        self.native = pil_font(str(self.script_font), size, weight)
        asc, desc = self.latin.getmetrics()
        self.ascent = asc
        self.line_h = int(size * 1.38)

    def _use_latin(self, tok):
        return is_latin(tok) or self.script_font == LATIN_FONT

    @lru_cache(maxsize=4096)
    def render(self, tok, color=(255, 255, 255)):
        """-> (RGBA image, baseline_y_in_image, advance)."""
        if not tok:
            return Image.new("RGBA", (1, 1), (0, 0, 0, 0)), 0, 0
        if self._use_latin(tok) or not self.shape:
            f = self.latin if self._use_latin(tok) else self.native
            l, t, r, b = f.getbbox(tok, anchor="ls")
            W, H = max(1, r - l + 4), max(1, b - t + 4)
            img = Image.new("RGBA", (W, H), tuple(color) + (0,))
            from PIL import ImageDraw
            ImageDraw.Draw(img).text((2 - l, 2 - t), tok, font=f, fill=tuple(color) + (255,), anchor="ls")
            return img, 2 - t, f.getlength(tok)
        img, base, adv, _ = _hb_render(tok, self.script_font, self.size, color, self.rtl, self.lang)
        return img, base, adv

    def width(self, tok):
        return self.render(tok)[2]

    def space(self):
        return self.latin.getlength(" ") * 1.05


def outlined(img, radius, color):
    """Add an outline (stroke) around a rendered token image."""
    pad = radius + 2
    W, H = img.width + pad * 2, img.height + pad * 2
    a = Image.new("L", (W, H), 0)
    a.paste(img.getchannel("A"), (pad, pad))
    grown = a.filter(ImageFilter.MaxFilter(radius * 2 + 1))
    out = Image.new("RGBA", (W, H), tuple(color) + (0,))
    out.putalpha(grown)
    out.alpha_composite(img, (pad, pad))
    return out, pad
