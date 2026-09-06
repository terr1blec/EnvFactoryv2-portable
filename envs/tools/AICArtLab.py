"""AIC Art Lab — a deterministic Jupyter data-science environment reproducing the
Art Institute of Chicago public API (artworks, agents, places, exhibitions), IIIF
image services, provenance parsing, and pandas/plotly/generative-art helpers.

All state lives in the Pydantic `AICState` model; tools read and mutate
`self.config` only.

When Pillow or pandas are not installed in the host environment, a bundled
pure-Python backend (deterministic RGB rasterizer + a compact DataFrame) is
substituted so every exposed tool can complete legitimate calls from reachable
state.  When the real libraries are present they are used instead.
"""

import base64
import hashlib
import io
import json
import math
import os
import random
import re
import shutil
import struct
import tempfile
import traceback
import zlib
from contextlib import redirect_stderr, redirect_stdout
from functools import cmp_to_key
from typing import Dict, List, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------- #
# Optional scientific stack (the notebook substrate degrades gracefully).
# --------------------------------------------------------------------------- #
try:
    from PIL import Image, ImageDraw, ImageFont

    _HAS_PIL = True
    _RESAMPLE = getattr(getattr(Image, "Resampling", None), "LANCZOS", None) or getattr(
        Image, "LANCZOS", 1
    )
except Exception:  # pragma: no cover
    Image = None
    ImageDraw = None
    ImageFont = None
    _HAS_PIL = False
    _RESAMPLE = None

try:
    import pandas as pd

    _HAS_PANDAS = True
except Exception:  # pragma: no cover
    pd = None
    _HAS_PANDAS = False

# --------------------------------------------------------------------------- #
# Bundled pure-Python image backend (used only when Pillow is unavailable).
# --------------------------------------------------------------------------- #
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_COLOR_NAMES = {
    "white": (255, 255, 255),
    "black": (0, 0, 0),
    "red": (255, 0, 0),
    "green": (0, 128, 0),
    "lime": (0, 255, 0),
    "blue": (0, 0, 255),
    "yellow": (255, 255, 0),
    "cyan": (0, 255, 255),
    "magenta": (255, 0, 255),
    "gray": (128, 128, 128),
    "grey": (128, 128, 128),
    "orange": (255, 165, 0),
    "purple": (128, 0, 128),
    "brown": (165, 42, 42),
}


def _to_rgb(color) -> Tuple[int, int, int]:
    """Normalize a Pillow-style color to an RGB triple."""
    if color is None:
        return (0, 0, 0)
    if isinstance(color, str):
        return _COLOR_NAMES.get(color.lower(), (0, 0, 0))
    if isinstance(color, (int, float)):
        c = int(color) & 255
        return (c, c, c)
    return (int(color[0]) & 255, int(color[1]) & 255, int(color[2]) & 255)


def _png_chunk(ctype: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + ctype
        + data
        + struct.pack(">I", zlib.crc32(ctype + data) & 0xFFFFFFFF)
    )


class _FallbackImage:
    """Minimal pure-Python RGB image compatible with the Pillow calls used here.

    Pixels are stored as a list-of-lists of RGB tuples.  Images serialize to
    PNG (zlib) so cached images round-trip through JSON base64 state.
    """

    def __init__(self, size, color=(0, 0, 0)):
        self.width = int(size[0])
        self.height = int(size[1])
        self.size = (self.width, self.height)
        self.mode = "RGB"
        self.format = None
        c = _to_rgb(color)
        self._pixels = [[c for _ in range(self.width)] for _ in range(self.height)]

    def _copy(self):
        out = _FallbackImage(self.size, (0, 0, 0))
        out._pixels = [row[:] for row in self._pixels]
        out.mode = self.mode
        return out

    def convert(self, mode="RGB"):
        if mode in ("RGB", "RGBA", "P"):
            out = self._copy()
            out.mode = mode
            return out
        if mode == "L":
            out = _FallbackImage(self.size, (0, 0, 0))
            out.mode = "L"
            for y in range(self.height):
                row = self._pixels[y]
                outrow = out._pixels[y]
                for x in range(self.width):
                    r, g, b = row[x]
                    outrow[x] = (int(0.299 * r + 0.587 * g + 0.114 * b),) * 3
            return out
        return self._copy()

    def resize(self, size, resample=None):
        nw, nh = int(size[0]), int(size[1])
        out = _FallbackImage((nw, nh), (0, 0, 0))
        if self.width == 0 or self.height == 0 or nw == 0 or nh == 0:
            return out
        for y in range(nh):
            sy = min(self.height - 1, int((y + 0.5) * self.height / nh))
            row = self._pixels[sy]
            outrow = out._pixels[y]
            for x in range(nw):
                sx = min(self.width - 1, int((x + 0.5) * self.width / nw))
                outrow[x] = row[sx]
        return out

    def paste(self, im, box=(0, 0)):
        x0, y0 = int(box[0]), int(box[1])
        for y in range(im.height):
            ty = y0 + y
            if not (0 <= ty < self.height):
                continue
            row = im._pixels[y]
            outrow = self._pixels[ty]
            for x in range(im.width):
                tx = x0 + x
                if 0 <= tx < self.width:
                    outrow[tx] = row[x]

    def quantize(self, colors=256, method=None):
        hist = {}
        for row in self._pixels:
            for px in row:
                hist[px] = hist.get(px, 0) + 1
        top = sorted(hist.items(), key=lambda t: (-t[1], t[0]))[:colors]
        palette = [c for c, _ in top]
        if not palette:
            palette = [(0, 0, 0)]
        index_map = {}
        for idx, c in enumerate(palette):
            index_map.setdefault(c, idx)

        def nearest(c):
            best_i, best_d = 0, None
            for i, pc in enumerate(palette):
                d = (c[0] - pc[0]) ** 2 + (c[1] - pc[1]) ** 2 + (c[2] - pc[2]) ** 2
                if best_d is None or d < best_d:
                    best_d, best_i = d, i
            return best_i

        out = _FallbackQuantizedImage(self.size, palette)
        for y in range(self.height):
            row = self._pixels[y]
            outrow = out._indices[y]
            for x in range(self.width):
                outrow[x] = index_map.get(row[x], nearest(row[x]))
        return out

    def load(self):
        return None

    def save(self, fp, format=None, **kwargs):
        fmt = (format or "PNG").upper()
        if fmt in ("PNG", "JPEG", "JPG"):
            # Pillow is asked for JPEG in _store_image, but we emit PNG bytes;
            # both our decoder and a real Pillow open() sniff magic bytes, so
            # the cached payload round-trips regardless of the backend.
            fp.write(self._encode_png())
        else:
            raise ValueError("unsupported format %r" % (fmt,))

    def getpixel(self, xy):
        return self._pixels[int(xy[1])][int(xy[0])]

    def _encode_png(self) -> bytes:
        ihdr = struct.pack(">IIBBBBB", self.width, self.height, 8, 2, 0, 0, 0)
        raw = bytearray()
        for row in self._pixels:
            raw.append(0)  # filter type 0 (None)
            for px in row:
                raw.append(px[0])
                raw.append(px[1])
                raw.append(px[2])
        return (
            _PNG_SIGNATURE
            + _png_chunk(b"IHDR", ihdr)
            + _png_chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + _png_chunk(b"IEND", b"")
        )

    @staticmethod
    def _decode_png(data):
        if not data.startswith(_PNG_SIGNATURE):
            raise ValueError("not a PNG image")
        pos = 8
        width = height = bitdepth = colortype = None
        idat = []
        while pos < len(data):
            length = struct.unpack(">I", data[pos:pos + 4])[0]
            ctype = data[pos + 4:pos + 8]
            chunk = data[pos + 8:pos + 8 + length]
            pos += 12 + length
            if ctype == b"IHDR":
                (width, height, bitdepth, colortype,
                 _comp, _filt, _inter) = struct.unpack(">IIBBBBB", chunk)
            elif ctype == b"IDAT":
                idat.append(chunk)
            elif ctype == b"IEND":
                break
        if width is None or height is None:
            raise ValueError("missing IHDR")
        channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(colortype, 3)
        if bitdepth != 8:
            raise ValueError("unsupported bit depth %d" % (bitdepth,))
        stride = width * channels
        raw = zlib.decompress(b"".join(idat))
        img = _FallbackImage((width, height), (0, 0, 0))
        prev = bytearray(stride)
        off = 0
        bpp = channels
        for y in range(height):
            ftype = raw[off]
            off += 1
            line = bytearray(raw[off:off + stride])
            off += stride
            if ftype == 1:  # Sub
                for i in range(bpp, stride):
                    line[i] = (line[i] + line[i - bpp]) & 255
            elif ftype == 2:  # Up
                for i in range(stride):
                    line[i] = (line[i] + prev[i]) & 255
            elif ftype == 3:  # Average
                for i in range(stride):
                    left = line[i - bpp] if i >= bpp else 0
                    line[i] = (line[i] + ((left + prev[i]) >> 1)) & 255
            elif ftype == 4:  # Paeth
                for i in range(stride):
                    a = line[i - bpp] if i >= bpp else 0
                    b = prev[i]
                    c = prev[i - bpp] if i >= bpp else 0
                    p = a + b - c
                    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                    pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                    line[i] = (line[i] + pr) & 255
            row = img._pixels[y]
            if channels == 1:
                for x in range(width):
                    v = line[x]
                    row[x] = (v, v, v)
            elif channels == 3:
                for x in range(width):
                    row[x] = (line[x * 3], line[x * 3 + 1], line[x * 3 + 2])
            else:
                for x in range(width):
                    row[x] = (line[x * 4], line[x * 4 + 1], line[x * 4 + 2])
            prev = line
        img.mode = "RGB"
        img.format = "PNG"
        return img

    def __repr__(self):
        return "<FallbackImage mode=RGB size=%dx%d>" % (self.width, self.height)


class _FallbackQuantizedImage:
    """Result of _FallbackImage.quantize: palette indices plus color table."""

    def __init__(self, size, palette):
        self.width, self.height = int(size[0]), int(size[1])
        self.size = (self.width, self.height)
        self.mode = "P"
        self._palette = palette
        self._indices = [[0] * self.width for _ in range(self.height)]

    def getpalette(self):
        flat = []
        for c in self._palette:
            flat.extend([c[0], c[1], c[2]])
        flat.extend([0] * (768 - len(flat)))
        return flat

    def getcolors(self, maxcolors=None):
        counts = {}
        for row in self._indices:
            for idx in row:
                counts[idx] = counts.get(idx, 0) + 1
        if maxcolors is not None and len(counts) > maxcolors:
            return None
        return [(cnt, idx) for idx, cnt in counts.items()]


class _FallbackDraw:
    """Rasterizer mirroring the small subset of PIL.ImageDraw used by this module."""

    def __init__(self, img):
        self.img = img

    @staticmethod
    def _color(c):
        if c is None:
            return None
        return _to_rgb(c)

    def _set(self, x, y, color):
        x = int(x)
        y = int(y)
        if 0 <= x < self.img.width and 0 <= y < self.img.height:
            self.img._pixels[y][x] = color

    def line(self, xy, fill=None, width=1, joint=None):
        color = self._color(fill)
        if color is None:
            return
        x0, y0 = xy[0]
        x1, y1 = xy[1]
        x0, y0, x1, y1 = int(round(x0)), int(round(y0)), int(round(x1)), int(round(y1))
        w = max(1, int(width))
        half = w // 2
        if y0 == y1:  # horizontal fast path
            xs0, xs1 = sorted((x0, x1))
            for yy in range(y0 - half, y0 - half + w):
                if not (0 <= yy < self.img.height):
                    continue
                row = self.img._pixels[yy]
                lo = max(0, xs0)
                hi = min(self.img.width - 1, xs1)
                for x in range(lo, hi + 1):
                    row[x] = color
            return
        if x0 == x1:  # vertical fast path
            ys0, ys1 = sorted((y0, y1))
            for xx in range(x0 - half, x0 - half + w):
                if not (0 <= xx < self.img.width):
                    continue
                lo = max(0, ys0)
                hi = min(self.img.height - 1, ys1)
                for y in range(lo, hi + 1):
                    self.img._pixels[y][xx] = color
            return
        dx = abs(x1 - x0)
        dy = -abs(y1 - y0)
        sx = 1 if x0 < x1 else -1
        sy = 1 if y0 < y1 else -1
        err = dx + dy
        while True:
            for ox in range(-half, w - half):
                for oy in range(-half, w - half):
                    self._set(x0 + ox, y0 + oy, color)
            if x0 == x1 and y0 == y1:
                break
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x0 += sx
            if e2 <= dx:
                err += dx
                y0 += sy

    def rectangle(self, xy, fill=None, outline=None, width=1):
        color = self._color(fill)
        if color is None:
            return
        x0, y0, x1, y1 = (int(round(v)) for v in xy)
        if x1 < x0:
            x0, x1 = x1, x0
        if y1 < y0:
            y0, y1 = y1, y0
        x0 = max(x0, 0)
        y0 = max(y0, 0)
        x1 = min(x1, self.img.width - 1)
        y1 = min(y1, self.img.height - 1)
        for y in range(y0, y1 + 1):
            row = self.img._pixels[y]
            for x in range(x0, x1 + 1):
                row[x] = color

    def ellipse(self, xy, fill=None, outline=None, width=1):
        color = self._color(fill)
        if color is None:
            return
        x0, y0, x1, y1 = (float(v) for v in xy)
        cx = (x0 + x1) / 2.0
        cy = (y0 + y1) / 2.0
        rx = abs(x1 - x0) / 2.0
        ry = abs(y1 - y0) / 2.0
        if rx <= 0 or ry <= 0:
            return
        y_start = max(0, int(math.floor(cy - ry)))
        y_end = min(self.img.height - 1, int(math.ceil(cy + ry)))
        x_start = max(0, int(math.floor(cx - rx)))
        x_end = min(self.img.width - 1, int(math.ceil(cx + rx)))
        for y in range(y_start, y_end + 1):
            row = self.img._pixels[y]
            for x in range(x_start, x_end + 1):
                if ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 <= 1.0:
                    row[x] = color

    def polygon(self, xy, fill=None, outline=None, width=1):
        color = self._color(fill)
        if color is None:
            return
        pts = [(int(round(v[0])), int(round(v[1]))) for v in xy]
        if len(pts) < 3:
            return
        n = len(pts)
        ymin = max(0, min(p[1] for p in pts))
        ymax = min(self.img.height - 1, max(p[1] for p in pts))
        for y in range(ymin, ymax + 1):
            xs = []
            for i in range(n):
                x1, y1 = pts[i]
                x2, y2 = pts[(i + 1) % n]
                if (y1 <= y < y2) or (y2 <= y < y1):
                    xs.append(x1 + (y - y1) * (x2 - x1) / (y2 - y1))
            if not xs:
                continue
            xs.sort()
            row = self.img._pixels[y]
            for i in range(0, len(xs) - 1, 2):
                x_start = max(0, int(math.ceil(min(xs[i], xs[i + 1]))))
                x_end = min(self.img.width - 1, int(math.floor(max(xs[i], xs[i + 1]))))
                for x in range(x_start, x_end + 1):
                    row[x] = color

    def text(self, xy, text, fill=None, font=None, anchor=None, **kwargs):
        color = self._color(fill)
        if color is None or text is None:
            return
        x0, y0 = int(round(xy[0])), int(round(xy[1]))
        text = str(text)
        w = len(text) * 6
        h = 10
        x1 = min(self.img.width - 1, x0 + w)
        y1 = min(self.img.height - 1, y0 + h)
        for y in range(max(0, y0), y1 + 1):
            row = self.img._pixels[y]
            for x in range(max(0, x0), x1 + 1):
                row[x] = color

    def point(self, xy, fill=None):
        color = self._color(fill)
        if color is None:
            return
        if isinstance(xy, (list, tuple)) and xy and isinstance(xy[0], (list, tuple)):
            for p in xy:
                self._set(int(round(p[0])), int(round(p[1])), color)
        else:
            self._set(int(round(xy[0])), int(round(xy[1])), color)


class _FallbackFont:
    """Placeholder font object (getbbox only)."""

    def getbbox(self, text):
        return (0, 0, len(str(text)) * 6, 10)


class _FallbackImageModule:
    Image = _FallbackImage
    MEDIANCUT = "mediancut"
    LANCZOS = 1
    NEAREST = 0
    BILINEAR = 2
    BICUBIC = 3

    class Resampling:
        LANCZOS = 1
        NEAREST = 0
        BILINEAR = 2
        BICUBIC = 3

    @staticmethod
    def new(mode, size, color=(0, 0, 0)):
        img = _FallbackImage(size, color)
        img.mode = mode
        return img

    @staticmethod
    def open(fp):
        data = fp.read()
        if data.startswith(_PNG_SIGNATURE):
            return _FallbackImage._decode_png(data)
        raise ValueError("cannot identify image file")

    @staticmethod
    def frombytes(mode, size, data):
        img = _FallbackImage(size, (0, 0, 0))
        channels = {"RGB": 3, "RGBA": 4, "L": 1, "P": 1}.get(mode, 3)
        pos = 0
        for y in range(img.height):
            row = img._pixels[y]
            for x in range(img.width):
                if channels == 3:
                    row[x] = (data[pos], data[pos + 1], data[pos + 2])
                    pos += 3
                elif channels == 4:
                    row[x] = (data[pos], data[pos + 1], data[pos + 2])
                    pos += 4
                else:
                    v = data[pos]
                    row[x] = (v, v, v)
                    pos += 1
        img.mode = "RGB"
        return img


class _FallbackDrawModule:
    @staticmethod
    def Draw(img):
        return _FallbackDraw(img)


class _FallbackFontModule:
    @staticmethod
    def load_default():
        return _FallbackFont()

    @staticmethod
    def truetype(*args, **kwargs):
        return _FallbackFont()


if not _HAS_PIL:
    Image = _FallbackImageModule
    ImageDraw = _FallbackDrawModule
    ImageFont = _FallbackFontModule
    _RESAMPLE = Image.LANCZOS


# --------------------------------------------------------------------------- #
# Bundled pure-Python pandas substitute (used only when pandas is unavailable).
# --------------------------------------------------------------------------- #
class _Series:
    """A one-dimensional column of values with a pandas-like surface."""

    def __init__(self, data, name=None):
        self._data = list(data)
        self.name = name

    def tolist(self):
        return list(self._data)

    def __iter__(self):
        return iter(self._data)

    def __len__(self):
        return len(self._data)

    def __getitem__(self, key):
        return self._data[key]

    def __eq__(self, other):
        return [x == other for x in self._data]

    def __repr__(self):
        return "Series(%r, name=%r)" % (self._data, self.name)


class _LocIndexer:
    def __init__(self, df):
        self.df = df

    def __getitem__(self, key):
        if isinstance(key, slice):
            labels = self.df._index
            start = labels.index(key.start) if key.start in labels else 0
            stop = labels.index(key.stop) + 1 if key.stop in labels else len(labels)
            return self.df._slice(start, stop)
        if key in self.df._index:
            i = self.df._index.index(key)
            return _Series([self.df._records[i][c] for c in self.df._columns], name=key)
        raise KeyError(key)


class _IlocIndexer:
    def __init__(self, df):
        self.df = df

    def __getitem__(self, key):
        if isinstance(key, int):
            i = key if key >= 0 else key + len(self.df)
            if not (0 <= i < len(self.df)):
                raise IndexError(key)
            return _Series(
                [self.df._records[i][c] for c in self.df._columns],
                name=self.df._index[i],
            )
        if isinstance(key, slice):
            start = key.start or 0
            stop = key.stop if key.stop is not None else len(self.df)
            return self.df._slice(start, stop)
        raise IndexError(key)


class _DataFrame:
    """Compact deterministic DataFrame substitute covering the operations this
    environment uses: json-normalized construction, set_index, sort_values,
    reset_index, to_dict, to_html, and basic column access."""

    def __init__(self, data=None, columns=None, index=None, dtype=None):
        self._columns = []
        self._records = []
        self._index = []
        self._index_name = None
        if isinstance(data, dict):
            cols = list(data.keys())
            n = max((len(data[c]) for c in cols), default=0)
            self._columns = cols
            self._records = [
                {c: data[c][i] if i < len(data[c]) else None for c in cols}
                for i in range(n)
            ]
        elif isinstance(data, list) and data and all(isinstance(r, dict) for r in data):
            rows = list(data)
            if columns is not None:
                self._columns = list(columns)
            else:
                self._columns = []
                seen = set()
                for r in rows:
                    for k in r:
                        if k not in seen:
                            seen.add(k)
                            self._columns.append(k)
            self._records = [{c: r.get(c) for c in self._columns} for r in rows]
        elif isinstance(data, list) and data and all(isinstance(r, (list, tuple)) for r in data):
            if columns is None:
                columns = [str(i) for i in range(len(data[0]))]
            self._columns = list(columns)
            self._records = [
                {c: (r[i] if i < len(r) else None) for i, c in enumerate(self._columns)}
                for r in data
            ]
        elif isinstance(data, list):
            self._columns = list(columns) if columns is not None else []
            self._records = []
        if columns is not None and not self._records:
            self._columns = list(columns)
        if index is not None:
            self._index = list(index)
        else:
            self._index = list(range(len(self._records)))

    # -- properties -------------------------------------------------------- #
    @property
    def columns(self):
        return list(self._columns)

    @property
    def index(self):
        return list(self._index)

    @property
    def shape(self):
        return (len(self._records), len(self._columns))

    @property
    def empty(self):
        return len(self._records) == 0

    @property
    def values(self):
        return [[r[c] for c in self._columns] for r in self._records]

    @property
    def dtypes(self):
        return {c: "object" for c in self._columns}

    @property
    def size(self):
        return len(self._records) * len(self._columns)

    def __len__(self):
        return len(self._records)

    def __iter__(self):
        return iter(self._columns)

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        if name in self._columns:
            return _Series([r[name] for r in self._records], name=name)
        raise AttributeError(name)

    def __getitem__(self, key):
        if isinstance(key, str):
            return _Series([r[key] for r in self._records], name=key)
        if isinstance(key, list):
            out = _DataFrame()
            out._columns = [c for c in key if c in self._columns]
            out._records = [{c: r[c] for c in out._columns} for r in self._records]
            out._index = list(self._index)
            out._index_name = self._index_name
            return out
        raise KeyError(key)

    def __repr__(self):
        return self.to_string()

    def _slice(self, start, end):
        out = _DataFrame()
        out._columns = list(self._columns)
        out._records = [dict(r) for r in self._records[start:end]]
        out._index = list(self._index[start:end])
        out._index_name = self._index_name
        return out

    # -- conversions ------------------------------------------------------- #
    def to_dict(self, orient="dict"):
        if orient == "records":
            return [dict(r) for r in self._records]
        if orient == "list":
            return {c: [r[c] for r in self._records] for c in self._columns}
        if orient == "index":
            return {
                self._index[i]: dict(self._records[i])
                for i in range(len(self._records))
            }
        if orient == "split":
            return {
                "index": list(self._index),
                "columns": list(self._columns),
                "data": [list(r[c] for c in self._columns) for r in self._records],
            }
        return {
            c: {self._index[i]: self._records[i][c] for i in range(len(self._records))}
            for c in self._columns
        }

    def to_html(self):
        parts = ['<table border="1" class="dataframe">']
        parts.append('<thead><tr style="text-align: right;"><th></th>')
        for c in self._columns:
            parts.append("<th>%s</th>" % c)
        parts.append("</tr></thead>")
        parts.append("<tbody>")
        for i, r in enumerate(self._records):
            parts.append("<tr><th>%s</th>" % self._index[i])
            for c in self._columns:
                parts.append("<td>%s</td>" % r[c])
            parts.append("</tr>")
        parts.append("</tbody></table>")
        return "".join(parts)

    def to_string(self):
        lines = []
        lines.append("  " + "  ".join(str(c) for c in self._columns))
        for i, r in enumerate(self._records):
            lines.append(
                "%s  %s"
                % (
                    self._index[i],
                    "  ".join(str(r[c]) for c in self._columns),
                )
            )
        return "\n".join(lines)

    # -- reshaping / sorting ---------------------------------------------- #
    def head(self, n=5):
        n = max(0, min(int(n), len(self._records)))
        return self._slice(0, n)

    def tail(self, n=5):
        n = max(0, min(int(n), len(self._records)))
        return self._slice(len(self._records) - n, len(self._records))

    def copy(self):
        return self._slice(0, len(self._records))

    def set_index(self, keys, drop=True, append=False, inplace=False):
        if isinstance(keys, str):
            keys = [keys]
        if not keys or any(k not in self._columns for k in keys):
            raise KeyError(keys)
        out = _DataFrame()
        out._columns = [c for c in self._columns if c not in keys]
        out._records = [{c: r[c] for c in out._columns} for r in self._records]
        if len(keys) == 1:
            out._index = [r[keys[0]] for r in self._records]
            out._index_name = keys[0]
        else:
            out._index = [tuple(r[k] for k in keys) for r in self._records]
            out._index_name = None
        return out

    def reset_index(self, drop=False, inplace=False):
        out = _DataFrame()
        if not drop and self._index_name is not None:
            out._columns = [self._index_name] + list(self._columns)
            out._records = [
                dict([(self._index_name, self._index[i])] + list(self._records[i].items()))
                for i in range(len(self._records))
            ]
        else:
            out._columns = list(self._columns)
            out._records = [dict(r) for r in self._records]
        out._index = list(range(len(out._records)))
        out._index_name = None
        return out

    def sort_values(self, by, ascending=True, inplace=False, kind="quicksort", na_position="last"):
        by_list = [by] if isinstance(by, str) else list(by)
        asc_list = (
            [ascending] * len(by_list)
            if isinstance(ascending, bool)
            else list(ascending)
        )
        for b in by_list:
            if b not in self._columns:
                raise KeyError(b)

        def cmp(i, j):
            for b, asc in zip(by_list, asc_list):
                vi = self._records[i][b]
                vj = self._records[j][b]
                if vi is None and vj is None:
                    continue
                if vi is None:
                    return 1 if na_position == "last" else -1
                if vj is None:
                    return -1 if na_position == "last" else 1
                try:
                    if vi == vj:
                        continue
                    less = vi < vj
                except TypeError:
                    less = str(vi) < str(vj)
                return (-1 if less else 1) if asc else (1 if less else -1)
            return 0

        order = sorted(range(len(self._records)), key=cmp_to_key(cmp))
        out = _DataFrame()
        out._columns = list(self._columns)
        out._records = [dict(self._records[i]) for i in order]
        out._index = [self._index[i] for i in order]
        out._index_name = self._index_name
        return out

    def iterrows(self):
        for i, idx in enumerate(self._index):
            yield idx, _Series([self._records[i][c] for c in self._columns], name=idx)

    @property
    def loc(self):
        return _LocIndexer(self)

    @property
    def iloc(self):
        return _IlocIndexer(self)


def _flatten_dict(obj, sep=".", prefix=""):
    out = {}
    for k, v in obj.items():
        key = "%s%s" % (prefix, k) if prefix else str(k)
        if isinstance(v, dict):
            out.update(_flatten_dict(v, sep, key + sep))
        else:
            out[key] = v
    return out


class _FallbackPandas:
    DataFrame = _DataFrame
    Series = _Series

    @staticmethod
    def json_normalize(data, record_path=None, meta=None, sep=".", max_level=None):
        if record_path is not None:
            rows = []
            for rec in data:
                sub = rec
                for part in record_path if isinstance(record_path, list) else [record_path]:
                    sub = sub.get(part, []) if isinstance(sub, dict) else []
                if not isinstance(sub, list):
                    sub = []
                for item in sub:
                    row = _flatten_dict(item, sep) if isinstance(item, dict) else {"0": item}
                    if meta:
                        for m in meta:
                            keys = m.split(sep) if isinstance(m, str) else m
                            val = rec
                            for k in keys:
                                val = val.get(k) if isinstance(val, dict) else None
                            row[sep.join(keys)] = val
                    rows.append(row)
            return _DataFrame(rows)
        if not isinstance(data, list):
            data = [data]
        rows = [_flatten_dict(r, sep) if isinstance(r, dict) else {"0": r} for r in data]
        return _DataFrame(rows)


if not _HAS_PANDAS:
    pd = _FallbackPandas


# --------------------------------------------------------------------------- #
# Constants (verbatim AIC envelope contents).
# --------------------------------------------------------------------------- #
_ARTWORK_LICENSE = (
    "The `description` field in this response is licensed under a Creative Commons "
    "Attribution 4.0 Generic License (CC-By) and the Terms and Conditions of artic.edu. "
    "All other data in this response is licensed under a Creative Commons Zero (CC0) "
    "1.0 designation and the Terms and Conditions of artic.edu."
)
_SHORT_LICENSE = (
    "The data in this response is licensed under a Creative Commons Zero (CC0) "
    "1.0 designation and the Terms and Conditions of artic.edu."
)
_LICENSE_LINKS = [
    "https://creativecommons.org/publicdomain/zero/1.0/",
    "https://www.artic.edu/terms",
]
_VERSION = "1.14"

_METHOD_KEYWORDS = [
    "by descent",
    "bequeathed",
    "auctioned",
    "transferred",
    "purchased",
    "acquired",
    "sold",
    "given",
    "donated",
    "commissioned",
    "lent",
]


def _link(model: str, id_: int) -> str:
    return f"https://api.artic.edu/api/v1/{model}/{id_}"


def _info_artworks() -> Dict[str, object]:
    return {
        "license_text": _ARTWORK_LICENSE,
        "license_links": _LICENSE_LINKS,
        "version": _VERSION,
    }


def _info_short() -> Dict[str, object]:
    return {
        "license_text": _SHORT_LICENSE,
        "license_links": _LICENSE_LINKS,
        "version": _VERSION,
    }


# --------------------------------------------------------------------------- #
# Database schema — Pydantic v2 models.
# --------------------------------------------------------------------------- #
class Thumbnail(BaseModel):
    """IIIF thumbnail metadata for an artwork."""

    lqip: str = Field(default="", description="Low-quality image placeholder data URI")
    width: int = Field(default=0, ge=0, description="Thumbnail pixel width")
    height: int = Field(default=0, ge=0, description="Thumbnail pixel height")
    alt_text: str = Field(default="", description="Accessible alt text")


class Color(BaseModel):
    """Dominant HSL color object served by the AIC API."""

    h: int = Field(default=0, ge=0, le=360, description="Hue")
    l: int = Field(default=0, ge=0, le=100, description="Lightness")
    s: int = Field(default=0, ge=0, le=100, description="Saturation")
    percentage: float = Field(default=0.0, ge=0, description="Share of the image")
    population: int = Field(default=0, ge=0, description="Pixel population")


class Artwork(BaseModel):
    """Central collection object; carries dates, medium, style, provenance and images."""

    id: int = Field(..., ge=0, description="Unique collections identifier")
    api_model: str = Field(default="artworks", description='REST resource type; always "artworks"')
    api_link: str = Field(default="", description="REST API link for this artwork")
    title: str = Field(default="", description="Work title")
    main_reference_number: str = Field(default="", description="Accession number assigned upon acquisition")
    artist_id: Optional[int] = Field(default=None, description="Preferred artist agent id; join key to Agent")
    artist_title: Optional[str] = Field(default=None, description="Preferred artist display name")
    artist_display: Optional[str] = Field(default=None, description="Curator-written creator line")
    date_start: Optional[int] = Field(default=None, description="Creation period start year")
    date_end: Optional[int] = Field(default=None, description="Creation period end year")
    date_display: Optional[str] = Field(default=None, description="Curator-written display date")
    medium_display: Optional[str] = Field(default=None, description="Substances/materials, e.g. 'Oil on canvas'")
    dimensions: Optional[str] = Field(default=None, description="House-style dimensions")
    provenance_text: Optional[str] = Field(default=None, description="Free-form semicolon-separated ownership history")
    credit_line: Optional[str] = Field(default=None, description="How the work entered the collection")
    place_of_origin: Optional[str] = Field(default=None, description="Where creation/design/production took place")
    department_title: Optional[str] = Field(default=None, description="Curatorial department")
    classification_titles: List[str] = Field(default_factory=list, description="Classification terms")
    style_titles: List[str] = Field(default_factory=list, description="Style terms")
    image_id: Optional[str] = Field(default=None, description="Preferred IIIF image identifier")
    alt_image_ids: List[str] = Field(default_factory=list, description="Non-preferred IIIF image identifiers")
    is_public_domain: bool = Field(default=False, description="Public-domain flag")
    thumbnail: Optional[Thumbnail] = Field(default=None, description="IIIF thumbnail metadata")
    color: Optional[Color] = Field(default=None, description="Dominant HSL color object")
    colorfulness: float = Field(default=0.0, ge=0, description="Unbounded positive colorfulness measure")


class Agent(BaseModel):
    """Artist/maker record resolved from Artwork.artist_id."""

    id: int = Field(..., description="Agent identifier")
    api_model: str = Field(default="agents", description='REST resource type; always "agents"')
    api_link: str = Field(default="", description="REST API link for this agent")
    title: str = Field(default="", description="Agent name")
    sort_title: str = Field(default="", description="Sortable name, last name first")
    alt_titles: List[str] = Field(default_factory=list, description="Alternate names")
    birth_date: Optional[int] = Field(default=None, description="Lifespan birth year")
    death_date: Optional[int] = Field(default=None, description="Lifespan death year")
    ulan_id: Optional[int] = Field(default=None, description="Getty ULAN identifier")


class Place(BaseModel):
    """TGN-reconciled geography used to geolocate provenance cities."""

    id: int = Field(..., description="Place identifier; may be a negative synthetic id")
    api_model: str = Field(default="places", description='REST resource type; always "places"')
    api_link: str = Field(default="", description="REST API link for this place")
    title: str = Field(default="", description="Place name")
    tgn_id: Optional[int] = Field(default=None, description="Getty Thesaurus of Geographic Names id")
    latitude: Optional[float] = Field(default=None, description="Latitude coordinate")
    longitude: Optional[float] = Field(default=None, description="Longitude coordinate")


class Exhibition(BaseModel):
    """An organized presentation of artworks; the join key for 'where was this shown'."""

    id: int = Field(..., description="Exhibition identifier")
    api_model: str = Field(default="exhibitions", description='REST resource type; always "exhibitions"')
    api_link: str = Field(default="", description="REST API link for this exhibition")
    title: str = Field(default="", description="Exhibition name")
    is_featured: bool = Field(default=False, description="Whether featured on the museum website")
    position: int = Field(default=-1, description="Featured ordering; -1 means not featured")
    short_description: Optional[str] = Field(default=None, description="Brief description")
    web_url: Optional[str] = Field(default=None, description="Website URL")
    image_url: Optional[str] = Field(default=None, description="Hero image URL")
    status: str = Field(default="Closed", description='Exhibition status: "Open" or "Closed"')
    aic_start_at: Optional[str] = Field(default=None, description="Opening datetime, ISO 8601 with offset")
    aic_end_at: Optional[str] = Field(default=None, description="Closing datetime, ISO 8601 with offset")
    gallery_id: Optional[int] = Field(default=None, description="Main housing gallery id")
    gallery_title: Optional[str] = Field(default=None, description="Main housing gallery title")
    artwork_ids: List[int] = Field(default_factory=list, description="Artwork ids in the exhibition")
    artwork_titles: List[str] = Field(default_factory=list, description="Artwork titles aligned with artwork_ids")
    artist_ids: List[int] = Field(default_factory=list, description="Artist agent ids shown")
    site_ids: List[int] = Field(default_factory=list, description="Related microsite ids")
    image_id: Optional[str] = Field(default=None, description="Exhibition IIIF image identifier")
    alt_image_ids: List[str] = Field(default_factory=list, description="Alternate exhibition image identifiers")
    document_ids: List[int] = Field(default_factory=list, description="Related documentation asset ids")


class WorkspaceFile(BaseModel):
    """Persistent file in the notebook workspace (UTF-8 text or base64-encoded bytes)."""

    path: str = Field(default="", description="Workspace-relative file path")
    content: str = Field(default="", description="UTF-8 file content, or base64-encoded bytes")


class ImageCacheEntry(BaseModel):
    """In-memory image cache entry, serialized as base64 so the full state round-trips."""

    key: str = Field(default="", description="Cache key: '{image_id}:{size}' or 'url:{url}'")
    image_b64: str = Field(default="", description="Base64-encoded JPEG payload")
    width: int = Field(default=0, ge=0, description="Image pixel width")
    height: int = Field(default=0, ge=0, description="Image pixel height")
    format: str = Field(default="JPEG", description="Encoded image format")
    warned: bool = Field(default=False, description="Whether a non-public-domain warning was emitted")


# Convenience aliases for the serializable kernel-variable pool.
KernelScalar = Union[int, float, str, bool, None]
KernelValue = Union[KernelScalar, List[KernelScalar], Dict[str, KernelScalar]]


# --------------------------------------------------------------------------- #
# Seed data builders.
# --------------------------------------------------------------------------- #
ARTIST_DISPLAY = {
    34348: "Lawrence Carmichael Earle\nAmerican, 1845-1921",
    5192: "Grant Wood\nAmerican, 1891\u20131942",
    35379: "Gustave Caillebotte\nFrench, 1848\u20131894",
    36351: "Edouard Manet\nFrench, 1832\u20131883",
    36352: "Georges Seurat\nFrench, 1859\u20131891",
    35577: "Claude Monet\nFrench, 1840\u20131926",
    37279: "Pierre-Auguste Renoir\nFrench, 1841\u20131919",
    35809: "Berthe Morisot\nFrench, 1841\u20131895",
    36252: "Vincent van Gogh\nDutch, 1853\u20131890",
    36720: "Pablo Picasso\nSpanish, 1881\u20131973",
    35800: "Edward Hopper\nAmerican, 1882\u20131967",
    37042: "Katsushika Hokusai\nJapanese, 1760\u20131849",
    37000: "Georgia O'Keeffe\nAmerican, 1887\u20131986",
    44708: "Alma Thomas\nAmerican, 1891\u20131978",
    37292: "Marc Chagall\nRussian-French, 1887\u20131985",
    37031: "Mark Rothko\nAmerican, born Russia, 1903\u20131970",
    37055: "Mary Cassatt\nAmerican, 1844\u20131926",
    37090: "Henri de Toulouse-Lautrec\nFrench, 1864\u20131901",
    35822: "Archibald John Motley Jr.\nAmerican, 1891\u20131981",
    35811: "Kerry James Marshall\nAmerican, born 1955",
    36500: "Paul C\u00e9zanne\nFrench, 1839\u20131906",
}


def _art_row(
    id_: int,
    title: str,
    ref: str,
    dept: Optional[str],
    artist: Optional[str],
    artist_id: Optional[int],
    date_start: Optional[int] = None,
    date_end: Optional[int] = None,
    date_display: Optional[str] = None,
    medium: Optional[str] = None,
    dimensions: Optional[str] = None,
    credit_line: Optional[str] = None,
    place_of_origin: Optional[str] = None,
    pd: bool = False,
    image_id: Optional[str] = None,
    classification: Optional[List[str]] = None,
    style: Optional[List[str]] = None,
    provenance: Optional[str] = None,
    colorfulness: float = 0.0,
    color: Optional[Color] = None,
    thumbnail: Optional[Thumbnail] = None,
    artist_display: Optional[str] = None,
) -> Dict[str, object]:
    return {
        "id": id_,
        "api_model": "artworks",
        "api_link": _link("artworks", id_),
        "title": title,
        "main_reference_number": ref,
        "department_title": dept,
        "artist_title": artist,
        "artist_id": artist_id,
        "artist_display": artist_display or ARTIST_DISPLAY.get(artist_id, artist),
        "date_start": date_start,
        "date_end": date_end,
        "date_display": date_display,
        "medium_display": medium,
        "dimensions": dimensions,
        "credit_line": credit_line,
        "place_of_origin": place_of_origin,
        "is_public_domain": pd,
        "image_id": image_id,
        "classification_titles": classification or [],
        "style_titles": style or [],
        "provenance_text": provenance,
        "colorfulness": colorfulness,
        "color": color,
        "thumbnail": thumbnail,
        "alt_image_ids": [],
    }


def _build_artwork_rows() -> List[Dict[str, object]]:
    _lqip = "data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw=="
    rows = [
        _art_row(4, "Priest and Boy", "1880.1", "Prints and Drawings", "Lawrence Carmichael Earle", 34348,
                 date_start=1865, date_end=1880, date_display="n.d.",
                 medium="Watercolor over graphite on cream wove paper",
                 dimensions="47.2 \u00d7 34.5 cm (18 5/8 \u00d7 13 5/8 in.)",
                 credit_line="The Charles Deering Collection", place_of_origin="United States", pd=True,
                 image_id="1753b638-d4fb-8e45-3db9-92dde7f053da",
                 classification=["drawings (visual works)", "prints and drawing"],
                 colorfulness=18.8599, color=Color(h=43, l=49, s=16, percentage=0.011841978998862765, population=116),
                 thumbnail=Thumbnail(lqip=_lqip, width=557, height=768,
                                     alt_text="A work made of watercolor over graphite on cream wove paper.")),
        _art_row(9, "The Bay of Marseille, Seen from L'Estaque", "1933.1113", "Painting and Sculpture of Europe",
                 "Paul C\u00e9zanne", 36500, date_start=1885, date_display="1885",
                 medium="Oil on canvas", dimensions="64.8 \u00d7 81.3 cm (25 1/2 \u00d7 32 in.)",
                 credit_line="Mr. and Mrs. Martin A. Ryerson Collection", place_of_origin="France", pd=True,
                 image_id="d6e8f0a2-b4c6-4d7e-9f1a-3b4c5d6e7f82", style=["Post-Impressionism"]),
        _art_row(11, "Still Life with Apples and a Pot of Primroses", "1933.1115", "Painting and Sculpture of Europe",
                 "Paul C\u00e9zanne", 36500, date_start=1890, date_display="c. 1890",
                 medium="Oil on canvas", dimensions="58.4 \u00d7 73.7 cm (23 \u00d7 29 in.)",
                 credit_line="Mr. and Mrs. Martin A. Ryerson Collection", place_of_origin="France", pd=True,
                 image_id="e7f9a1b3-c5d7-4e8f-8a2b-4c5d6e7f8a93", style=["Post-Impressionism"]),
        _art_row(16, "The Basket of Apples", "1926.252", "Painting and Sculpture of Europe",
                 "Paul C\u00e9zanne", 36500, date_start=1893, date_display="c. 1893",
                 medium="Oil on canvas", dimensions="65 \u00d7 80 cm (25 5/8 \u00d7 31 1/2 in.)",
                 credit_line="Helen Birch Bartlett Memorial Collection", place_of_origin="France", pd=True,
                 image_id="f8a0b2c4-d6e8-4f9a-9b3c-5d6e7f8a9ba4", style=["Post-Impressionism"]),
        _art_row(19, "Two Sisters (On the Terrace)", "1933.1119", "Painting and Sculpture of Europe",
                 "Pierre-Auguste Renoir", 37279, date_start=1881, date_display="1881",
                 medium="Oil on canvas", dimensions="100.4 \u00d7 80.9 cm (39 1/2 \u00d7 31 7/8 in.)",
                 credit_line="Mr. and Mrs. Martin A. Ryerson Collection", place_of_origin="France", pd=True,
                 image_id="a9b1c3d5-e7f9-4a0b-8c4d-6e7f8a9b0cb5", style=["Impressionism"]),
        _art_row(20, "The Seine at Chatou", "1933.1120", "Painting and Sculpture of Europe",
                 "Pierre-Auguste Renoir", 37279, date_start=1879, date_display="c. 1879",
                 medium="Oil on canvas", dimensions="45.7 \u00d7 55.9 cm (18 \u00d7 22 in.)",
                 credit_line="Mr. and Mrs. Martin A. Ryerson Collection", place_of_origin="France", pd=True,
                 image_id="b0c2d4e6-f8a0-4b1c-9d5e-7f8a9b0c1dc6", style=["Impressionism"]),
        _art_row(22, "Acrobats at the Cirque Fernando (Francisca and Angelina)", "1922.478",
                 "Painting and Sculpture of Europe", "Pierre-Auguste Renoir", 37279, date_start=1879, date_display="1879",
                 medium="Oil on canvas", dimensions="131 \u00d7 98 cm (51 1/2 \u00d7 38 1/2 in.)",
                 credit_line="Mr. and Mrs. Lewis Larned Coburn Memorial Collection", place_of_origin="France", pd=True,
                 image_id="c1d3e5f7-a9b1-4c2d-8e6f-8a9b0c1d2e37", style=["Impressionism"]),
        _art_row(23, "A Vase of Flowers", "1933.1123", "Painting and Sculpture of Europe",
                 "Pierre-Auguste Renoir", 37279, date_start=1875, date_display="c. 1875",
                 medium="Oil on canvas", dimensions="45.7 \u00d7 38.1 cm (18 \u00d7 15 in.)",
                 credit_line="Mr. and Mrs. Martin A. Ryerson Collection", place_of_origin="France", pd=True,
                 image_id="d2e4f6a8-b0c2-4d3e-9f7a-9b0c1d2e3f48", style=["Impressionism"]),
        _art_row(24, "Child with a Hoop", "1933.1124", "Painting and Sculpture of Europe",
                 "Pierre-Auguste Renoir", 37279, date_start=1885, date_display="c. 1885",
                 medium="Oil on canvas", dimensions="124.5 \u00d7 76.8 cm (49 \u00d7 30 1/4 in.)",
                 credit_line="Mr. and Mrs. Martin A. Ryerson Collection", place_of_origin="France", pd=True,
                 image_id="e3f5a7b9-c1d3-4e4f-8a8b-0c1d2e3f4a59", style=["Impressionism"]),
        _art_row(25, "Sunlight in the Conservatory", "1933.1125", "Painting and Sculpture of Europe",
                 "Pierre-Auguste Renoir", 37279, date_start=1888, date_display="c. 1888",
                 medium="Oil on canvas", dimensions="60.3 \u00d7 49.5 cm (23 3/4 \u00d7 19 1/2 in.)",
                 credit_line="Mr. and Mrs. Martin A. Ryerson Collection", place_of_origin="France", pd=True,
                 image_id="f4a6b8c0-d2e4-4f5a-9b9c-1d2e3f4a5b60", style=["Impressionism"]),
        _art_row(6565, "American Gothic", "1930.934", "Arts of the Americas", "Grant Wood", 5192,
                 date_start=1930, date_end=1930, date_display="1930",
                 medium="Oil on beaverboard", dimensions="78 \u00d7 65.3 cm (30 3/4 \u00d7 25 3/4 in.)",
                 credit_line="Friends of American Art Collection", place_of_origin="United States", pd=True,
                 image_id="a58c1d3e-9b64-4b7a-8f0d-9c2e1f3a4b5c",
                 classification=["painting"], style=["Regionalism", "twentieth century"]),
        _art_row(20684, "Paris Street; Rainy Day", "1964.336", "Painting and Sculpture of Europe",
                 "Gustave Caillebotte", 35379, date_start=1877, date_display="1877",
                 medium="Oil on canvas", dimensions="212.2 \u00d7 276.2 cm (83 1/2 \u00d7 108 3/4 in.)",
                 credit_line="Charles H. and Mary F. S. Worcester Collection", place_of_origin="France", pd=True,
                 image_id="b6c2f4a0-1d5e-4f6a-9b8c-7a3e2f4d5c6b",
                 classification=["painting"], style=["Impressionism"]),
        _art_row(27992, "A Sunday on La Grande Jatte \u2014 1884", "1926.224", "Painting and Sculpture of Europe",
                 "Georges Seurat", 36352, date_start=1884, date_end=1886,
                 date_display="1884\u201386, border added 1888\u201389",
                 medium="Oil on canvas", dimensions="207.5 \u00d7 308.1 cm (81 3/4 \u00d7 121 1/4 in.)",
                 credit_line="Helen Birch Bartlett Memorial Collection", place_of_origin="France", pd=True,
                 image_id="2d484387-2509-5e8e-2c43-22f9981972eb",
                 classification=["painting", "modern and contemporary art"],
                 style=["Pointillism", "nineteenth century", "19th century", "Post-Impressionism", "Impressionism"],
                 colorfulness=0.0, color=Color(h=59, l=52, s=12, percentage=0.002095873918287094, population=1217),
                 provenance="By descent to Mme. Seurat, the artist's mother (died 1899), Paris, 1891; "
                           "by descent to Emile Seurat, the artist's brother; sold for 800 francs to "
                           "Casimir Br\u00fbu, Paris, 1900; given by him to his daughter, Lucie, Paris, 1900; "
                           "Lucie Br\u00fbu Cousturier and Edmond Cousturier, Paris; sold for $20,000 possibly "
                           "through Charles Vildrac, Paris to Frederic Clay and Helen Birch Bartlett, Chicago, 1924; "
                           "given to the Art Institute, 1926."),
        _art_row(28560, "The Bedroom", "1926.417", "Painting and Sculpture of Europe",
                 "Vincent van Gogh", 36252, date_start=1889, date_display="1889",
                 medium="Oil on canvas", dimensions="73.7 \u00d7 92.1 cm (29 \u00d7 36 1/4 in.)",
                 credit_line="Helen Birch Bartlett Memorial Collection", place_of_origin="France", pd=True,
                 image_id="c3d5e6f7-8a9b-4c1d-8e2f-3a4b5c6d7e8f",
                 classification=["painting"], style=["Post-Impressionism"]),
        _art_row(28067, "The Old Guitarist", "1926.253", "Modern Art",
                 "Pablo Picasso", 36720, date_start=1903, date_end=1904, date_display="1903\u201304",
                 medium="Oil on panel", dimensions="122.9 \u00d7 82.6 cm (48 3/8 \u00d7 32 1/2 in.)",
                 credit_line="Helen Birch Bartlett Memorial Collection", place_of_origin="Spain", pd=True,
                 image_id="d4e6f8a0-b2c4-4d6e-9f0a-1b2c3d4e5f60",
                 classification=["painting"], style=["twentieth century", "Blue Period"]),
        _art_row(111628, "Nighthawks", "1942.51", "Arts of the Americas", "Edward Hopper", 35800,
                 date_start=1942, date_end=1942, date_display="1942",
                 medium="Oil on canvas", dimensions="84.1 \u00d7 152.4 cm (33 1/8 \u00d7 60 in.)",
                 credit_line="Friends of American Art Collection", place_of_origin="United States", pd=False,
                 image_id="e5f7a9b1-c3d5-4e7f-8a0b-2c3d4e5f6a71",
                 classification=["painting"], style=["twentieth century", "American Scene"]),
        _art_row(16568, "Water Lilies", "1933.1157", "Painting and Sculpture of Europe",
                 "Claude Monet", 35577, date_start=1906, date_display="1906",
                 medium="Oil on canvas", dimensions="89.9 \u00d7 92.7 cm (35 3/8 \u00d7 36 1/2 in.)",
                 credit_line="Mr. and Mrs. Martin A. Ryerson Collection", place_of_origin="France", pd=True,
                 image_id="3c27b499-af56-f0d5-93b5-a7f2f1ad5813",
                 classification=["painting"], style=["Impressionism"],
                 thumbnail=Thumbnail(lqip=_lqip, width=8808, height=8460,
                                     alt_text="Painting of a pond seen up close spotted with thickly painted "
                                              "pink and white water lilies and a shadow across the top third.")),
        _art_row(16571, "Arrival of the Normandy Train, Gare Saint-Lazare", "1933.1158",
                 "Painting and Sculpture of Europe", "Claude Monet", 35577, date_start=1877, date_display="1877",
                 medium="Oil on canvas", dimensions="80.3 \u00d7 98.1 cm (31 5/8 \u00d7 38 5/8 in.)",
                 credit_line="Mr. and Mrs. Martin A. Ryerson Collection", place_of_origin="France", pd=True,
                 image_id="0f1cc0e0-e42e-be16-3f71-2022da38cb93",
                 classification=["painting"], style=["Impressionism"],
                 thumbnail=Thumbnail(lqip=_lqip, width=6786, height=5092,
                                     alt_text="Loosely painted image of an open-air train station with a huge "
                                              "plume of white smoke and a huddled crowd.")),
        _art_row(64818, "Stacks of Wheat (End of Summer)", "1985.1103", "Painting and Sculpture of Europe",
                 "Claude Monet", 35577, date_start=1890, date_end=1891, date_display="1890\u201391",
                 medium="Oil on canvas", dimensions="60 \u00d7 100 cm (23 5/8 \u00d7 39 3/8 in.)",
                 credit_line="Restricted gift of the Searle Family Trust", place_of_origin="France", pd=True,
                 image_id="f6a8b0c2-d4e6-4f8a-9b1c-3d4e5f6a7b82",
                 classification=["painting"], style=["Impressionism"]),
        _art_row(89503, "Under the Wave off Kanagawa (The Great Wave)", "1928.1086", "Arts of Asia",
                 "Katsushika Hokusai", 37042, date_start=1830, date_end=1832, date_display="c. 1830/32",
                 medium="Color woodblock print", dimensions="25.7 \u00d7 37.9 cm (10 1/8 \u00d7 14 15/16 in.)",
                 credit_line="Clarence Buckingham Collection", place_of_origin="Japan", pd=True,
                 image_id="a7b9c1d3-e5f7-4a8b-9c2d-4e5f6a7b8c93",
                 classification=["prints (visual works)"], style=["ukiyo-e"]),
        _art_row(24306, "Blue and Green Music", "1969.835", "Arts of the Americas",
                 "Georgia O'Keeffe", 37000, date_start=1919, date_end=1921, date_display="1919/1921",
                 medium="Oil on canvas", dimensions="58.4 \u00d7 48.3 cm (23 \u00d7 19 in.)",
                 credit_line="Gift of the artist", place_of_origin="United States", pd=True,
                 image_id="b8c0d2e4-f6a8-4b9c-8d3e-5f6a7b8c9da4",
                 classification=["painting"], style=["twentieth century", "American Modernism"]),
        _art_row(100858, "Sky above Clouds IV", "1983.821", "Arts of the Americas",
                 "Georgia O'Keeffe", 37000, date_start=1965, date_display="1965",
                 medium="Oil on canvas", dimensions="243.8 \u00d7 731.5 cm (96 \u00d7 288 in.)",
                 credit_line="Gift of the artist", place_of_origin="United States", pd=False,
                 image_id="c9d1e3f5-a7b9-4c0d-9e4f-6a7b8c9d0eb5",
                 classification=["painting"], style=["twentieth century", "American Modernism"]),
        _art_row(129884, "Starry Night and the Astronauts", "1994.36", "Contemporary Art",
                 "Alma Thomas", 44708, date_start=1972, date_end=1972, date_display="1972",
                 medium="Acrylic on canvas", dimensions="152.4 \u00d7 134.6 cm (60 \u00d7 53 in.)",
                 credit_line="Purchased with funds provided by Mary P. Hines in memory of her mother, Frances W. Pick",
                 place_of_origin="United States", pd=False,
                 image_id="e966799b-97ee-1cc6-bd2f-a94b4b8bb8f9",
                 classification=["painting", "modern and contemporary art"], style=["contemporary"],
                 provenance="The artist; sold to Martha Jackson Gallery [later Anderson Gallery, Buffalo, NY], "
                           "New York, Oct. 9, 1973 [invoice; copy in curatorial object file]; sold to the Art "
                           "Institute of Chicago, Mar. 14, 1994."),
        _art_row(59426, "White Crucifixion", "1946.925", "Modern Art",
                 "Marc Chagall", 37292, date_start=1938, date_display="1938",
                 medium="Oil on canvas", dimensions="154.3 \u00d7 139.7 cm (60 3/4 \u00d7 55 in.)",
                 credit_line="Gift of the artist", place_of_origin="France", pd=False,
                 image_id="d0e2f4a6-b8c0-4d1e-8f5a-7b8c9d0e1f26",
                 classification=["painting"], style=["twentieth century", "Surrealism"]),
        _art_row(100472, "Untitled (Purple, White, and Red)", "1983.509", "Contemporary Art",
                 "Mark Rothko", 37031, date_start=1953, date_display="1953",
                 medium="Oil on canvas", dimensions="198.1 \u00d7 176.5 cm (78 \u00d7 69 1/2 in.)",
                 credit_line="Gift of the artist", place_of_origin="United States", pd=False,
                 image_id="e1f3a5b7-c9d1-4e2f-9a6b-8c9d0e1f2a37",
                 classification=["painting"], style=["Color Field", "Abstract Expressionism"]),
        _art_row(111442, "The Child's Bath", "1910.2", "Arts of the Americas",
                 "Mary Cassatt", 37055, date_start=1893, date_display="1893",
                 medium="Oil on canvas", dimensions="100.3 \u00d7 66.2 cm (39 1/2 \u00d7 26 1/8 in.)",
                 credit_line="Robert A. Waller Fund", place_of_origin="France", pd=True,
                 image_id="f2a4b6c8-d0e2-4f3a-8b7c-9d0e1f2a3b48",
                 classification=["painting"], style=["Impressionism"]),
        _art_row(61128, "At the Moulin Rouge", "1928.610", "Painting and Sculpture of Europe",
                 "Henri de Toulouse-Lautrec", 37090, date_start=1892, date_end=1895, date_display="1892/95",
                 medium="Oil on canvas", dimensions="123.2 \u00d7 141 cm (48 1/2 \u00d7 55 1/2 in.)",
                 credit_line="Joseph Winterbotham Collection", place_of_origin="France", pd=True,
                 image_id="a3b5c7d9-e1f3-4a4b-9c8d-0e1f2a3b4c59",
                 classification=["painting"], style=["Post-Impressionism"]),
        _art_row(117266, "Nightlife", "1992.89", "Arts of the Americas",
                 "Archibald John Motley Jr.", 35822, date_start=1943, date_display="1943",
                 medium="Oil on canvas", dimensions="91.4 \u00d7 121.3 cm (36 \u00d7 47 3/4 in.)",
                 credit_line="The Art Institute of Chicago, through prior gift of Mary Toy North Norton",
                 place_of_origin="United States", pd=False,
                 image_id="b4c6d8e0-f2a4-4b5c-8d9e-1f2a3b4c5d60",
                 classification=["painting"], style=["twentieth century"]),
        _art_row(137125, "Many Mansions", "1995.147", "Contemporary Art",
                 "Kerry James Marshall", 35811, date_start=1994, date_display="1994",
                 medium="Acrylic on canvas", dimensions="295.9 \u00d7 411.5 cm (116 1/2 \u00d7 162 in.)",
                 credit_line="Through prior gift of the Society for Contemporary Art", place_of_origin="United States", pd=False,
                 image_id="c5d7e9f1-a3b5-4c6d-9e0f-2a3b4c5d6e71",
                 classification=["painting", "modern and contemporary art"], style=["contemporary"]),
        _art_row(81557, "Seascape", "1950.1035", "Painting and Sculpture of Europe",
                 "Edouard Manet", 36351, date_start=1864, date_display="1864",
                 medium="Oil on canvas", dimensions="56.5 \u00d7 73.7 cm (22 1/4 \u00d7 29 in.)",
                 credit_line="Gift of Mrs. Potter Palmer", place_of_origin="France", pd=True,
                 image_id="a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c57", style=["Impressionism"]),
        _art_row(103101, "Marine", "1999.512", "Painting and Sculpture of Europe",
                 "Edouard Manet", 36351, date_start=1864, date_display="1864",
                 medium="Oil on canvas", dimensions="55 \u00d7 73 cm (21 5/8 \u00d7 28 3/4 in.)",
                 credit_line="Through prior gift of the Searle Family Trust", place_of_origin="France", pd=True,
                 image_id="b2c3d4e5-f6a7-4b8c-9d0e-1f2a3b4c5d01", style=["Impressionism"]),
        _art_row(81572, "Trouville (Grey and Green, the Silver Sea)", "1950.1045", "Painting and Sculpture of Europe",
                 "Edouard Manet", 36351, date_start=1865, date_display="1865",
                 medium="Oil on canvas", dimensions="45.7 \u00d7 73 cm (18 \u00d7 28 3/4 in.)",
                 credit_line="Gift of Mrs. Potter Palmer", place_of_origin="France", pd=True,
                 image_id="c3d4e5f6-a7b8-4c9d-8e0f-2a3b4c5d6e72", style=["Impressionism"]),
        _art_row(14598, "The Beach at Sainte-Adresse", "1933.428", "Painting and Sculpture of Europe",
                 "Edouard Manet", 36351, date_start=1864, date_display="1864",
                 medium="Oil on canvas", dimensions="73 \u00d7 91 cm (28 3/4 \u00d7 35 7/8 in.)",
                 credit_line="Mr. and Mrs. Lewis Larned Coburn Memorial Collection", place_of_origin="France", pd=True,
                 image_id="d4e5f6a7-b8c9-4d0e-9f1a-3b4c5d6e7f83", style=["Impressionism"]),
        _art_row(14620, "Cliff Walk at Pourville", "1950.1035", "Painting and Sculpture of Europe",
                 "Claude Monet", 35577, date_start=1882, date_display="1882",
                 medium="Oil on canvas", dimensions="65 \u00d7 81 cm (25 5/8 \u00d7 31 7/8 in.)",
                 credit_line="Gift of Mrs. Potter Palmer", place_of_origin="France", pd=True,
                 image_id="e5f6a7b8-c9d0-4e1f-8a2b-4c5d6e7f8a94", style=["Impressionism"]),
        _art_row(44892, "Fish (Still Life)", "1937.1028", "Painting and Sculpture of Europe",
                 "Edouard Manet", 36351, date_start=1864, date_display="1864",
                 medium="Oil on canvas", dimensions="73 \u00d7 92 cm (28 3/4 \u00d7 36 1/4 in.)",
                 credit_line="Gift of Mrs. Potter Palmer", place_of_origin="France", pd=True,
                 image_id="f6a7b8c9-d0e1-4f2a-9b3c-5d6e7f8a9ba5", style=["Impressionism"]),
        _art_row(81533, "The Races at Longchamp", "1933.429", "Painting and Sculpture of Europe",
                 "Edouard Manet", 36351, date_start=1866, date_display="1866",
                 medium="Oil on canvas", dimensions="43.8 \u00d7 84.5 cm (17 1/4 \u00d7 33 1/4 in.)",
                 credit_line="Mr. and Mrs. Lewis Larned Coburn Memorial Collection", place_of_origin="France", pd=True,
                 image_id="a7b8c9d0-e1f2-4a3b-8c4d-6e7f8a9b0ca6", style=["Impressionism"]),
    ]
    return rows


def _seed_artworks() -> Dict[int, Artwork]:
    return {r["id"]: Artwork(**r) for r in _build_artwork_rows()}


def _seed_agents() -> Dict[int, Agent]:
    rows = [
        (34348, "Lawrence Carmichael Earle", "Earle, Lawrence Carmichael", 1845, 1921, None),
        (5192, "Grant Wood", "Wood, Grant", 1891, 1942, None),
        (35379, "Gustave Caillebotte", "Caillebotte, Gustave", 1848, 1894, None),
        (36351, "Edouard Manet", "Manet, Edouard", 1832, 1883, None),
        (36352, "Georges Seurat", "Seurat, Georges", 1859, 1891, None),
        (35577, "Claude Monet", "Monet, Claude", 1840, 1926, 32776),
        (37279, "Pierre-Auguste Renoir", "Renoir, Pierre-Auguste", 1841, 1919, 31),
        (35809, "Berthe Morisot", "Morisot, Berthe", 1841, 1895, None),
        (36252, "Vincent van Gogh", "Gogh, Vincent van", 1853, 1890, 24),
        (36720, "Pablo Picasso", "Picasso, Pablo", 1881, 1973, 4),
        (35800, "Edward Hopper", "Hopper, Edward", 1882, 1967, 63),
        (37042, "Katsushika Hokusai", "Hokusai, Katsushika", 1760, 1849, 21192),
        (37000, "Georgia O'Keeffe", "O'Keeffe, Georgia", 1887, 1986, 401),
        (44708, "Alma Thomas", "Thomas, Alma", 1891, 1978, None),
        (37292, "Marc Chagall", "Chagall, Marc", 1887, 1985, 107),
        (37031, "Mark Rothko", "Rothko, Mark", 1903, 1970, 47),
        (37055, "Mary Cassatt", "Cassatt, Mary", 1844, 1926, 24),
        (37090, "Henri de Toulouse-Lautrec", "Toulouse-Lautrec, Henri de", 1864, 1901, 24),
        (35822, "Archibald John Motley Jr.", "Motley, Archibald John Jr.", 1891, 1981, None),
        (35811, "Kerry James Marshall", "Marshall, Kerry James", 1955, None, None),
        (36500, "Paul C\u00e9zanne", "C\u00e9zanne, Paul", 1839, 1906, 26),
    ]
    agents = {}
    for id_, title, sort_title, birth, death, ulan in rows:
        agents[id_] = Agent(
            id=id_,
            api_model="agents",
            api_link=_link("agents", id_),
            title=title,
            sort_title=sort_title,
            birth_date=birth,
            death_date=death,
            ulan_id=ulan,
            alt_titles=[],
        )
    return agents


def _seed_places() -> Dict[int, Place]:
    rows = [
        (33519, "Paris", 48.8566, 2.3522, 700446),
        (33520, "Chicago", 41.8781, -87.6298, 701404),
        (33521, "New York", 40.7128, -74.0060, 700756),
        (33522, "London", 51.5074, -0.1278, 701178),
        (33523, "Amsterdam", 52.3676, 4.9041, 700785),
        (33524, "Brussels", 50.8503, 4.3517, 700786),
        (33525, "Berlin", 52.5200, 13.4050, 700803),
        (33526, "Vienna", 48.2082, 16.3738, 700804),
        (33527, "Rome", 41.9028, 12.4964, 700808),
        (33528, "Florence", 43.7696, 11.2558, 700548),
        (33529, "Madrid", 40.4168, -3.7038, 700791),
        (33530, "Zurich", 47.3769, 8.5417, 700850),
        (33531, "Geneva", 46.2044, 6.1432, 700837),
        (33532, "Tokyo", 35.6762, 139.6503, 700266),
        (33533, "Sana'a", 15.4, 44.2333, None),
        (-2147483613, "Peoria", 40.683, -89.583, None),
    ]
    places = {}
    for id_, title, lat, lon, tgn in rows:
        places[id_] = Place(
            id=id_,
            api_model="places",
            api_link=_link("places", id_),
            title=title,
            latitude=lat,
            longitude=lon,
            tgn_id=tgn,
        )
    return places


def _seed_exhibitions() -> Dict[int, Exhibition]:
    ex5 = Exhibition(
        id=5,
        api_model="exhibitions",
        api_link=_link("exhibitions", 5),
        title="Manet and the Sea",
        is_featured=False,
        position=-1,
        short_description=(
            "This landmark exhibition is devoted to the marine paintings of Edouard Manet "
            "(1832\u20131883), a little-studied but highly significant aspect of the career of "
            "the artist who is sometimes referred to as the father of Impressionism."
        ),
        web_url="https://www.artic.edu/exhibitions/5/manet-and-the-sea",
        image_url=(
            "https://artic-web.imgix.net/c1005a4f-71b3-4dab-9b88-43d4bf3dd07c/14598.jpg"
            "?auto=compress%2Cformat&fit=min&fm=jpg&q=80&rect=0%2C87%2C1024%2C576"
        ),
        status="Closed",
        aic_start_at="2003-10-20T00:00:00-05:00",
        aic_end_at="2004-01-04T00:00:00-06:00",
        gallery_id=2147475902,
        gallery_title="Regenstein Hall",
        artwork_ids=[81557, 103101, 81572, 14598, 14620, 44892, 81533],
        artwork_titles=[
            "Seascape",
            "Marine",
            "Trouville (Grey and Green, the Silver Sea)",
            "The Beach at Sainte-Adresse",
            "Cliff Walk at Pourville",
            "Fish (Still Life)",
            "The Races at Longchamp",
        ],
        artist_ids=[36351, 35577, 37279, 35809],
        site_ids=[12],
        image_id=None,
        alt_image_ids=[],
        document_ids=[],
    )

    def _simple(eid: int, title: str, status: str, artwork_ids: List[int], artwork_titles: List[str],
                artist_ids: List[int], description: str = None) -> Exhibition:
        return Exhibition(
            id=eid,
            api_model="exhibitions",
            api_link=_link("exhibitions", eid),
            title=title,
            is_featured=False,
            position=-1,
            short_description=description,
            web_url=f"https://www.artic.edu/exhibitions/{eid}",
            image_url=None,
            status=status,
            aic_start_at=None,
            aic_end_at=None,
            gallery_id=None,
            gallery_title=None,
            artwork_ids=artwork_ids,
            artwork_titles=artwork_titles,
            artist_ids=artist_ids,
            site_ids=[],
            image_id=None,
            alt_image_ids=[],
            document_ids=[],
        )

    exhibitions = {
        5: ex5,
        6: _simple(6, "Monet and Chicago", "Closed", [16568, 16571, 64818, 14620],
                   ["Water Lilies", "Arrival of the Normandy Train, Gare Saint-Lazare",
                    "Stacks of Wheat (End of Summer)", "Cliff Walk at Pourville"],
                   [35577], "A survey of Claude Monet's most beloved paintings in the Art Institute's collection."),
        7: _simple(7, "Van Gogh's Bedrooms", "Closed", [28560], ["The Bedroom"], [36252],
                   "An immersive exploration of Vincent van Gogh's three Bedroom paintings."),
        37: _simple(37, "Seurat and the Making of La Grande Jatte", "Closed", [27992],
                    ["A Sunday on La Grande Jatte \u2014 1884"], [36352],
                    "A deep dive into the drawings and studies behind Georges Seurat's masterpiece."),
        71: _simple(71, "Picasso: The Blue Period", "Closed", [28067], ["The Old Guitarist"], [36720],
                    "Pablo Picasso's Blue Period works in the Art Institute's collection."),
        73: _simple(73, "Renoir: Intimate Impressionism", "Closed", [19, 20, 22, 23, 24, 25],
                    ["Two Sisters (On the Terrace)", "The Seine at Chatou",
                     "Acrobats at the Cirque Fernando (Francisca and Angelina)", "A Vase of Flowers",
                     "Child with a Hoop", "Sunlight in the Conservatory"],
                    [37279], "Pierre-Auguste Renoir's intimate figure paintings and landscapes."),
        74: _simple(74, "Georgia O'Keeffe: A Life in Color", "Closed", [24306, 100858],
                    ["Blue and Green Music", "Sky above Clouds IV"], [37000],
                    "A celebration of Georgia O'Keeffe's color-driven modernism."),
        77: _simple(77, "Hokusai and Japanese Prints", "Closed", [89503],
                    ["Under the Wave off Kanagawa (The Great Wave)"], [37042],
                    "Katsushika Hokusai's woodblock prints, including the Great Wave."),
        84: _simple(84, "Kerry James Marshall: Many Mansions", "Open", [137125], ["Many Mansions"], [35811],
                    "Kerry James Marshall's monumental painting in the Contemporary Art galleries."),
        93: _simple(93, "American Gothic and Regionalism", "Closed", [6565], ["American Gothic"], [5192],
                    "Grant Wood's American Gothic and the regionalist movement in the Midwest."),
    }
    return exhibitions


def _seed_csv() -> str:
    lines = ["id,title,main_reference_number,department_title,artist_title"]
    for r in sorted(_build_artwork_rows(), key=lambda x: int(x["id"])):
        if r.get("main_reference_number"):
            lines.append(
                '{0},{1},{2},{3},{4}'.format(
                    r["id"], r["title"], r["main_reference_number"],
                    r.get("department_title") or "", r.get("artist_title") or ""
                )
            )
    return "\n".join(lines) + "\n"


def _seed_files() -> Dict[str, WorkspaceFile]:
    return {
        "getting-started/someArtworks.csv": WorkspaceFile(
            path="getting-started/someArtworks.csv", content=_seed_csv()
        )
    }


class AICState(BaseModel):
    """Top-level scenario model holding the complete AIC Art Lab state."""

    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current time as an ISO-8601 string")
    simulated_clock: int = Field(default=0, ge=0, description="Simulated monotonic clock for throttling")
    request_count: int = Field(default=0, ge=0, description="Number of accepted API requests")
    last_request_clock: int = Field(default=-1, description="Simulated clock of the last accepted request")
    iiif_url: str = Field(default="https://www.artic.edu/iiif/2", description="IIIF Image API base URL from AIC responses")
    website_url: str = Field(default="http://www.artic.edu", description="AIC website URL from AIC responses")
    artworks: Dict[int, Artwork] = Field(default_factory=_seed_artworks, description="Artworks keyed by artwork id")
    agents: Dict[int, Agent] = Field(default_factory=_seed_agents, description="Agents keyed by agent id")
    places: Dict[int, Place] = Field(default_factory=_seed_places, description="Places keyed by place id")
    exhibitions: Dict[int, Exhibition] = Field(default_factory=_seed_exhibitions, description="Exhibitions keyed by exhibition id")
    files: Dict[str, WorkspaceFile] = Field(default_factory=_seed_files, description="Workspace files keyed by relative path")
    image_cache: Dict[str, ImageCacheEntry] = Field(default_factory=dict, description="IIIF image cache keyed by (image_id, size)")
    displays: List[Dict[str, str]] = Field(default_factory=list, description="Captured notebook display payloads")
    warnings: List[str] = Field(default_factory=list, description="Non-public-domain image warnings")
    kernel_vars: Dict[str, KernelValue] = Field(default_factory=dict, description="Serializable Jupyter kernel globals")


DATABASE_SCHEMA = [Thumbnail, Color, Artwork, Agent, Place, Exhibition, WorkspaceFile, ImageCacheEntry, AICState]


# --------------------------------------------------------------------------- #
# Environment class.
# --------------------------------------------------------------------------- #
class AICArtLab:
    """AIC Art Lab — reproduces the Art Institute of Chicago public API plus
    notebook, plotting, and generative-art tooling."""

    def __init__(self, config: dict):
        self.config = AICState(**config)

    # -- internal helpers --------------------------------------------------- #
    @staticmethod
    def _error(type_: str, status: Optional[int] = None, message: str = "") -> dict:
        err: Dict[str, object] = {"type": type_}
        if status is not None:
            err["status"] = status
        if message:
            err["message"] = message
        return {"error": err}

    @staticmethod
    def _select_fields(record: dict, fields) -> dict:
        if fields is None:
            return record
        if isinstance(fields, str):
            names = [f.strip() for f in fields.split(",") if f.strip()]
        elif isinstance(fields, list):
            names = [str(f) for f in fields]
        else:
            return record
        return {k: v for k, v in record.items() if k in names}

    @staticmethod
    def _coerce_id(value) -> Optional[int]:
        if isinstance(value, bool):
            return None
        if isinstance(value, int):
            return value
        if isinstance(value, str):
            s = value.strip()
            if s.lstrip("-").isdigit():
                return int(s)
        return None

    @staticmethod
    def _parse_ids(ids) -> Optional[List[int]]:
        if ids is None:
            return None
        if isinstance(ids, str):
            parts = [p.strip() for p in ids.split(",") if p.strip()]
        elif isinstance(ids, list):
            parts = [p for p in ids if p is not None]
        else:
            return None
        result = []
        for p in parts:
            if isinstance(p, bool):
                return None
            if isinstance(p, int):
                result.append(p)
            elif isinstance(p, str) and p.lstrip("-").isdigit():
                result.append(int(p))
            else:
                return None
        return result

    def _envelope(self, data, info: dict) -> dict:
        return {
            "data": data,
            "info": info,
            "config": {"iiif_url": self.config.iiif_url, "website_url": self.config.website_url},
        }

    def _record_request(self) -> None:
        if self.config.simulated_clock < self.config.last_request_clock + 1:
            self.config.simulated_clock = self.config.last_request_clock + 1
        self.config.last_request_clock = self.config.simulated_clock
        self.config.request_count += 1

    # -- query / search machinery ------------------------------------------ #
    @staticmethod
    def _get_field(record: dict, field) -> object:
        if isinstance(field, str) and "." in field:
            cur = record
            for part in field.split("."):
                if not isinstance(cur, dict) or part not in cur:
                    return None
                cur = cur[part]
            return cur
        return record.get(field)

    def _validate_query(self, query) -> bool:
        if not isinstance(query, dict):
            return False
        for key, value in query.items():
            if key == "terms":
                if not isinstance(value, dict):
                    return False
                for _field, vals in value.items():
                    if not isinstance(vals, list):
                        return False
            elif key in ("term", "match"):
                if not isinstance(value, dict):
                    return False
            elif key == "range":
                if not isinstance(value, dict):
                    return False
                for _field, bounds in value.items():
                    if not isinstance(bounds, dict):
                        return False
            elif key == "exists":
                if not isinstance(value, dict) or "field" not in value:
                    return False
            elif key == "bool":
                if not isinstance(value, dict):
                    return False
                for sub in (
                    value.get("must", [])
                    + value.get("filter", [])
                    + value.get("should", [])
                    + value.get("must_not", [])
                ):
                    if not self._validate_query(sub):
                        return False
            else:
                return False
        return True

    def _validate_range_types(self, records, query) -> Optional[dict]:
        """Return an error dict if a range predicate mixes incompatible types.

        Range bounds are checked against the scalar values actually present in
        the target collection so a numeric field refuses non-numeric bounds and
        a text field refuses numeric bounds before any request is recorded.
        """
        if not isinstance(query, dict):
            return None
        for key, value in query.items():
            if key == "range" and isinstance(value, dict):
                for field, bounds in value.items():
                    if not isinstance(bounds, dict):
                        return self._error("ApiError", 400, "Invalid Search Query")
                    numeric_actual = False
                    string_actual = False
                    for obj in records.values():
                        v = self._get_field(obj.model_dump(), field)
                        if isinstance(v, bool):
                            continue
                        if isinstance(v, (int, float)):
                            numeric_actual = True
                        elif isinstance(v, str):
                            string_actual = True
                        if numeric_actual and string_actual:
                            break
                    for op, bound in bounds.items():
                        if op not in ("gte", "lte", "gt", "lt"):
                            return self._error("ApiError", 400, "Invalid Search Query")
                        if isinstance(bound, bool):
                            return self._error("ApiError", 400, "Invalid Search Query")
                        if numeric_actual:
                            if isinstance(bound, (int, float)):
                                continue
                            if isinstance(bound, str):
                                try:
                                    float(bound.strip())
                                except (TypeError, ValueError):
                                    return self._error("ApiError", 400, "Invalid Search Query")
                                continue
                            return self._error("ApiError", 400, "Invalid Search Query")
                        if string_actual:
                            if not isinstance(bound, str):
                                return self._error("ApiError", 400, "Invalid Search Query")
            elif key == "bool" and isinstance(value, dict):
                for sub in (
                    value.get("must", [])
                    + value.get("filter", [])
                    + value.get("should", [])
                    + value.get("must_not", [])
                ):
                    err = self._validate_range_types(records, sub)
                    if err is not None:
                        return err
        return None

    @staticmethod
    def _range_compare(actual, bound, op) -> bool:
        """Type-safe range comparison, coercing numeric strings on numeric fields."""
        if isinstance(actual, bool) or isinstance(bound, bool):
            return False
        if isinstance(actual, (int, float)) and isinstance(bound, str):
            try:
                s = bound.strip()
                bound = int(s) if s.lstrip("-").isdigit() else float(s)
            except (TypeError, ValueError):
                return False
        if isinstance(actual, str) and isinstance(bound, (int, float)):
            return False
        try:
            if op == "gte":
                return actual >= bound
            if op == "lte":
                return actual <= bound
            if op == "gt":
                return actual > bound
            if op == "lt":
                return actual < bound
        except TypeError:
            return False
        return False

    def _match_query(self, record: dict, query) -> bool:
        if not isinstance(query, dict):
            return True
        for key, value in query.items():
            if key == "term":
                for field, expected in value.items():
                    actual = self._get_field(record, field)
                    if isinstance(actual, list):
                        if expected not in actual:
                            return False
                    elif actual != expected:
                        return False
            elif key == "terms":
                for field, expected_list in value.items():
                    if not isinstance(expected_list, list):
                        return False
                    actual = self._get_field(record, field)
                    if not isinstance(actual, list):
                        if actual is None or actual not in expected_list:
                            return False
                    elif not any(item in expected_list for item in actual):
                        return False
            elif key == "match":
                for field, expected in value.items():
                    actual = self._get_field(record, field)
                    exp = str(expected).lower()
                    if isinstance(actual, list):
                        if not any(exp in str(v).lower() for v in actual):
                            return False
                    elif actual is None or exp not in str(actual).lower():
                        return False
            elif key == "range":
                for field, bounds in value.items():
                    actual = self._get_field(record, field)
                    if actual is None or isinstance(actual, bool) or not isinstance(
                        actual, (int, float, str)
                    ):
                        return False
                    for op, bound in bounds.items():
                        if op not in ("gte", "lte", "gt", "lt"):
                            return False
                        if not self._range_compare(actual, bound, op):
                            return False
            elif key == "exists":
                field = value.get("field")
                actual = self._get_field(record, field)
                if actual is None or actual == [] or actual == "":
                    return False
            elif key == "bool":
                for clause in value.get("must", []) + value.get("filter", []):
                    if not self._match_query(record, clause):
                        return False
                for clause in value.get("must_not", []):
                    if self._match_query(record, clause):
                        return False
                should = value.get("should", [])
                if should and not any(self._match_query(record, c) for c in should):
                    return False
        return True

    @staticmethod
    def _score_dict(d: dict, ql: Optional[str], weights: dict) -> float:
        score = 1.0
        if ql:
            for field, bonus in weights.items():
                val = d.get(field)
                if isinstance(val, list):
                    hay = " ".join(str(v).lower() for v in val if v is not None)
                else:
                    hay = str(val).lower() if val else ""
                if ql in hay:
                    score += bonus
        score += (10000 - int(d.get("id", 0))) / 1000000.0
        return round(score, 5)

    @staticmethod
    def _sort_value(v) -> object:
        if isinstance(v, list):
            return v[0] if v else None
        return v

    @staticmethod
    def _parse_sort(sort) -> Tuple[Optional[str], str]:
        if isinstance(sort, str) and sort.strip():
            field = sort.strip()
            if field.endswith(".keyword"):
                field = field[: -len(".keyword")]
            return field, "asc"
        if isinstance(sort, dict):
            for field, spec in sort.items():
                if isinstance(spec, dict):
                    order = spec.get("order", "asc")
                elif isinstance(spec, str):
                    order = spec
                else:
                    order = "asc"
                return field, str(order)
        return None, "asc"

    def _sort_items(self, items, sort) -> List[Tuple[float, object, dict]]:
        if sort is None:
            return sorted(items, key=lambda t: (-t[0], t[2].get("id", 0)))
        field, order = self._parse_sort(sort)
        if field is None:
            return sorted(items, key=lambda t: (-t[0], t[2].get("id", 0)))
        none_items = [t for t in items if self._sort_value(t[2].get(field)) is None]
        rest = [t for t in items if self._sort_value(t[2].get(field)) is not None]
        rest.sort(
            key=lambda t: (self._sort_value(t[2].get(field)), t[2].get("id", 0)),
            reverse=(order == "desc"),
        )
        return rest + none_items

    def _aggregate_facets(self, facets, items) -> dict:
        facets_list: List[str] = []
        if isinstance(facets, str):
            facets_list = [f.strip() for f in facets.split(",") if f.strip()]
        elif isinstance(facets, list):
            facets_list = [str(f) for f in facets]
        result = {}
        for field in facets_list:
            counts: Dict[object, int] = {}
            for _score, _obj, d in items:
                val = d.get(field)
                if isinstance(val, list):
                    for item in val:
                        if item is not None:
                            counts[item] = counts.get(item, 0) + 1
                elif val is not None:
                    counts[val] = counts.get(val, 0) + 1
            buckets = [
                {"key": k, "doc_count": v}
                for k, v in sorted(counts.items(), key=lambda t: (-t[1], str(t[0])))
            ]
            result[field] = {
                "doc_count_error_upper_bound": 0,
                "sum_other_doc_count": 0,
                "buckets": buckets,
            }
        return result

    def _search_internal(
        self,
        records: dict,
        info: dict,
        match_fields: List[str],
        weights: dict,
        q,
        query,
        fields,
        sort,
        facets,
        size,
        from_,
        record: bool = True,
    ) -> dict:
        if not isinstance(size, int) or isinstance(size, bool) or size < 0 or size > 100:
            return self._error("ApiError", 400, "Bad Request")
        if not isinstance(from_, int) or isinstance(from_, bool) or from_ < 0:
            return self._error("ApiError", 400, "Bad Request")
        if from_ + size > 10000:
            return self._error("ApiError", 400, "Invalid Search Query")
        if query is not None:
            if not isinstance(query, dict):
                return self._error("ApiError", 400, "Invalid Search Query")
            if not self._validate_query(query):
                return self._error("ApiError", 400, "Invalid Search Query")
            range_err = self._validate_range_types(records, query)
            if range_err is not None:
                return range_err
        if record:
            self._record_request()
        if q is not None and not isinstance(q, str):
            q = str(q)
        ql = q.strip().lower() if isinstance(q, str) and q.strip() else None
        items: List[Tuple[float, object, dict]] = []
        for obj in records.values():
            d = obj.model_dump()
            if ql:
                hay = " ".join(str(d.get(f, "") or "") for f in match_fields).lower()
                if ql not in hay:
                    continue
            if query is not None and not self._match_query(d, query):
                continue
            score = self._score_dict(d, ql, weights)
            items.append((score, obj, d))
        items = self._sort_items(items, sort)
        total = len(items)
        page_items = items[from_: from_ + size] if size > 0 else []
        data = []
        for score, _obj, d in page_items:
            out = dict(d)
            out["_score"] = score
            if fields is not None:
                out = self._select_fields(out, fields)
                out["_score"] = score
            data.append(out)
        pagination = {
            "total": total,
            "limit": size,
            "offset": from_,
            "total_pages": math.ceil(total / size) if size > 0 else None,
            "current_page": (from_ // size) + 1 if size > 0 else None,
        }
        env = {
            "preference": None,
            "pagination": pagination,
            "data": data,
            "info": info,
            "config": {"iiif_url": self.config.iiif_url, "website_url": self.config.website_url},
        }
        if facets:
            env["aggregations"] = self._aggregate_facets(facets, items)
        return env

    # -- AIC API client: artworks ------------------------------------------ #
    @tool
    def aic_get_artwork(self, artwork_id: int = None, fields: Union[str, list] = None) -> dict:
        """Fetch a single artwork record with optional field selection.

        Args:
            artwork_id: Artwork identifier.
            fields: Optional comma-separated field names or list of field names.

        Returns:
            Envelope dict with data, info, and config blocks.
        """
        aid = self._coerce_id(artwork_id)
        if aid is None or aid < 0:
            return self._error("ApiError", 400, "Bad Request")
        if aid not in self.config.artworks:
            return self._error("ApiError", 404, "Not Found")
        self._record_request()
        d = self.config.artworks[aid].model_dump()
        if fields is not None:
            d = self._select_fields(d, fields)
        return self._envelope(d, _info_artworks())

    @tool
    def aic_get_artworks(self, ids: Union[list, str] = None, fields: Union[str, list] = None) -> dict:
        """Batch-fetch up to 100 artwork records.

        Args:
            ids: List of artwork ids or a comma-separated string.
            fields: Optional comma-separated field names or list of field names.

        Returns:
            Listing envelope with pagination and a data list.
        """
        id_list = self._parse_ids(ids)
        if id_list is None:
            return self._error("ApiError", 400, "Bad Request")
        if len(id_list) > 100:
            return self._error("ApiError", 400, "Bad Request")
        self._record_request()
        data = []
        for i in id_list:
            if i in self.config.artworks:
                d = self.config.artworks[i].model_dump()
                if fields is not None:
                    d = self._select_fields(d, fields)
                data.append(d)
        pagination = {
            "total": len(data),
            "limit": len(id_list),
            "offset": 0,
            "total_pages": 1,
            "current_page": 1,
        }
        return {
            "pagination": pagination,
            "data": data,
            "info": _info_short(),
            "config": {"iiif_url": self.config.iiif_url, "website_url": self.config.website_url},
        }

    @tool
    def aic_search_artworks(
        self,
        q: str = None,
        query: dict = None,
        fields: Union[str, list] = None,
        sort: Union[str, dict] = None,
        facets: Union[str, list] = None,
        size: int = 10,
        from_: int = 0,
        page: int = None,
        limit: int = None,
    ) -> dict:
        """Search artworks by full text, Elasticsearch DSL, sort, and facets.

        Args:
            q: Full-text query string.
            query: Elasticsearch Query DSL dict.
            fields: Optional field selection.
            sort: Sort field string or ES sort dict.
            facets: Comma-separated field list for count aggregations.
            size: Number of records to return, max 100.
            from_: Zero-based offset.
            page: Convenience 1-based page (maps to from).
            limit: Convenience alias for size.

        Returns:
            Search envelope with preference, pagination, data, info, config, and aggregations.
        """
        if limit is not None:
            size = limit
        if page is not None:
            if not isinstance(page, int) or isinstance(page, bool) or page < 1:
                return self._error("ApiError", 400, "Bad Request")
            from_ = (page - 1) * size
        return self._search_internal(
            self.config.artworks,
            _info_artworks(),
            ["title", "artist_title", "artist_display", "medium_display", "department_title", "place_of_origin"],
            {"title": 10, "artist_title": 5, "artist_display": 5, "medium_display": 2, "department_title": 1,
             "place_of_origin": 1},
            q, query, fields, sort, facets, size, from_,
        )

    # -- AIC API client: agents -------------------------------------------- #
    @tool
    def aic_get_agent(self, agent_id: int = None, fields: Union[str, list] = None) -> dict:
        """Fetch a single agent (artist/maker) record.

        Args:
            agent_id: Agent identifier, typically from Artwork.artist_id.
            fields: Optional field selection.

        Returns:
            Envelope dict with data, info, and config blocks.
        """
        aid = self._coerce_id(agent_id)
        if aid is None:
            return self._error("ApiError", 400, "Bad Request")
        if aid not in self.config.agents:
            return self._error("ApiError", 404, "Not Found")
        self._record_request()
        d = self.config.agents[aid].model_dump()
        if fields is not None:
            d = self._select_fields(d, fields)
        return self._envelope(d, _info_short())

    @tool
    def aic_search_agents(
        self,
        q: str = None,
        query: dict = None,
        fields: Union[str, list] = None,
        sort: Union[str, dict] = None,
        facets: Union[str, list] = None,
        size: int = 10,
        from_: int = 0,
    ) -> dict:
        """Search agent records by name or structured query.

        Args:
            q: Full-text query string.
            query: Elasticsearch Query DSL dict.
            fields: Optional field selection.
            sort: Sort field string or ES sort dict.
            facets: Comma-separated field list for count aggregations.
            size: Number of records to return, max 100.
            from_: Zero-based offset.

        Returns:
            Search envelope.
        """
        return self._search_internal(
            self.config.agents, _info_short(), ["title", "sort_title"],
            {"title": 10, "sort_title": 5},
            q, query, fields, sort, facets, size, from_,
        )

    # -- AIC API client: places -------------------------------------------- #
    @tool
    def aic_get_place(self, place_id: int = None, fields: Union[str, list] = None) -> dict:
        """Fetch a single place (TGN-reconciled geography) record.

        Args:
            place_id: Place identifier; may be negative.
            fields: Optional field selection.

        Returns:
            Envelope dict with data, info, and config blocks.
        """
        pid = self._coerce_id(place_id)
        if pid is None:
            return self._error("ApiError", 400, "Bad Request")
        if pid not in self.config.places:
            return self._error("ApiError", 404, "Not Found")
        self._record_request()
        d = self.config.places[pid].model_dump()
        if fields is not None:
            d = self._select_fields(d, fields)
        return self._envelope(d, _info_short())

    @tool
    def aic_search_places(
        self,
        q: str = None,
        query: dict = None,
        fields: Union[str, list] = None,
        sort: Union[str, dict] = None,
        facets: Union[str, list] = None,
        size: int = 10,
        from_: int = 0,
    ) -> dict:
        """Geocode provenance mentions such as 'Paris' or 'Chicago' to place records.

        Args:
            q: Full-text query string.
            query: Elasticsearch Query DSL dict.
            fields: Optional field selection.
            sort: Sort field string or ES sort dict.
            facets: Comma-separated field list for count aggregations.
            size: Number of records to return, max 100.
            from_: Zero-based offset.

        Returns:
            Search envelope.
        """
        return self._search_internal(
            self.config.places, _info_short(), ["title"], {"title": 10},
            q, query, fields, sort, facets, size, from_,
        )

    # -- AIC API client: exhibitions --------------------------------------- #
    @tool
    def aic_get_exhibition(
        self,
        exhibition_id: int = None,
        fields: Union[str, list] = None,
        include: str = None,
    ) -> dict:
        """Fetch a single exhibition record, optionally embedding artworks or sites.

        Args:
            exhibition_id: Exhibition identifier.
            fields: Optional field selection.
            include: Optional include option: "artworks" or "sites".

        Returns:
            Envelope dict with data, info, and config blocks.
        """
        eid = self._coerce_id(exhibition_id)
        if eid is None:
            return self._error("ApiError", 400, "Bad Request")
        if eid not in self.config.exhibitions:
            return self._error("ApiError", 404, "Not Found")
        if include not in (None, "artworks", "sites"):
            return self._error("ApiError", 400, "Bad Request")
        self._record_request()
        ex = self.config.exhibitions[eid]
        d = ex.model_dump()
        if include == "artworks":
            d["artworks"] = [
                self.config.artworks[i].model_dump()
                for i in ex.artwork_ids
                if i in self.config.artworks
            ]
        elif include == "sites":
            d["sites"] = [
                {"id": sid, "title": f"Microsite {sid}", "api_model": "sites"}
                for sid in ex.site_ids
            ]
        if fields is not None:
            d = self._select_fields(d, fields)
        return self._envelope(d, _info_short())

    @tool
    def aic_search_exhibitions(
        self,
        q: str = None,
        query: dict = None,
        fields: Union[str, list] = None,
        sort: Union[str, dict] = None,
        facets: Union[str, list] = None,
        size: int = 10,
        from_: int = 0,
    ) -> dict:
        """Search exhibition records by title or description.

        Args:
            q: Full-text query string.
            query: Elasticsearch Query DSL dict.
            fields: Optional field selection.
            sort: Sort field string or ES sort dict.
            facets: Comma-separated field list for count aggregations.
            size: Number of records to return, max 100.
            from_: Zero-based offset.

        Returns:
            Search envelope.
        """
        return self._search_internal(
            self.config.exhibitions, _info_short(), ["title", "short_description"],
            {"title": 10, "short_description": 2},
            q, query, fields, sort, facets, size, from_,
        )

    # -- AIC API client: autocomplete / autosuggest / msearch -------------- #
    @tool
    def aic_autocomplete(self, q: str = None, size: int = 10) -> list:
        """Return a bare JSON array of title suggestions for typeahead.

        Args:
            q: Prefix or full-text query.
            size: Maximum number of suggestions.

        Returns:
            List of title strings.
        """
        if not isinstance(q, str) or not q.strip():
            return self._error("ApiError", 400, "Bad Request")
        if not isinstance(size, int) or isinstance(size, bool) or size < 0:
            return self._error("ApiError", 400, "Bad Request")
        self._record_request()
        ql = q.strip().lower()
        matches = []
        for art in sorted(self.config.artworks.values(), key=lambda a: a.id):
            hay = ((art.title or "") + " " + (art.artist_title or "")).lower()
            if ql in hay:
                matches.append(art.title)
            if len(matches) >= size:
                break
        return matches[:size]

    @tool
    def aic_autosuggest(self, q: str = None, size: int = 10) -> list:
        """Return a bare JSON array of source objects for typeahead.

        Args:
            q: Prefix or full-text query.
            size: Maximum number of suggestions.

        Returns:
            List of source dicts with id, title, and api_model.
        """
        if not isinstance(q, str) or not q.strip():
            return self._error("ApiError", 400, "Bad Request")
        if not isinstance(size, int) or isinstance(size, bool) or size < 0:
            return self._error("ApiError", 400, "Bad Request")
        self._record_request()
        ql = q.strip().lower()
        out = []
        for art in sorted(self.config.artworks.values(), key=lambda a: a.id):
            hay = ((art.title or "") + " " + (art.artist_title or "")).lower()
            if ql in hay:
                out.append({
                    "id": art.id, "title": art.title, "api_model": "artworks",
                    "api_link": art.api_link, "artist_title": art.artist_title,
                    "date_display": art.date_display, "image_id": art.image_id,
                })
        if len(out) < size:
            for ag in sorted(self.config.agents.values(), key=lambda a: a.id):
                hay = ((ag.title or "") + " " + (ag.sort_title or "")).lower()
                if ql in hay:
                    out.append({
                        "id": ag.id, "title": ag.title, "api_model": "agents",
                        "api_link": ag.api_link, "sort_title": ag.sort_title,
                        "birth_date": ag.birth_date, "death_date": ag.death_date,
                    })
        if len(out) < size:
            for ex in sorted(self.config.exhibitions.values(), key=lambda e: e.id):
                hay = ((ex.title or "") + " " + (ex.short_description or "")).lower()
                if ql in hay:
                    out.append({
                        "id": ex.id, "title": ex.title, "api_model": "exhibitions",
                        "api_link": ex.api_link, "status": ex.status,
                    })
        if len(out) < size:
            for pl in sorted(self.config.places.values(), key=lambda p: p.id):
                hay = (pl.title or "").lower()
                if ql in hay:
                    out.append({
                        "id": pl.id, "title": pl.title, "api_model": "places",
                        "api_link": pl.api_link, "latitude": pl.latitude, "longitude": pl.longitude,
                    })
        return out[:size]

    def _precheck_search(self, records, qd) -> Optional[dict]:
        """Validate one msearch sub-query before any state mutation.

        Mirrors the checks in _search_internal so a malformed sub-query is
        refused without consuming a request or altering the clock.
        """
        size = qd.get("size", 10)
        from_ = qd.get("from_", qd.get("from", 0))
        if not isinstance(size, int) or isinstance(size, bool) or size < 0 or size > 100:
            return self._error("ApiError", 400, "Bad Request")
        if not isinstance(from_, int) or isinstance(from_, bool) or from_ < 0:
            return self._error("ApiError", 400, "Bad Request")
        if from_ + size > 10000:
            return self._error("ApiError", 400, "Invalid Search Query")
        query = qd.get("query")
        if query is not None:
            if not isinstance(query, dict):
                return self._error("ApiError", 400, "Invalid Search Query")
            if not self._validate_query(query):
                return self._error("ApiError", 400, "Invalid Search Query")
            range_err = self._validate_range_types(records, query)
            if range_err is not None:
                return range_err
        return None

    @tool
    def aic_msearch(self, queries: list = None) -> list:
        """Run several artwork search queries in one request.

        Args:
            queries: List of search-query dicts.

        Returns:
            List of search envelopes, one per input query in input order.
        """
        if not isinstance(queries, list):
            return self._error("ApiError", 400, "Invalid Query")
        for qd in queries:
            if not isinstance(qd, dict):
                return self._error("ApiError", 400, "Invalid Query")
            precheck = self._precheck_search(self.config.artworks, qd)
            if precheck is not None:
                return precheck
        self._record_request()
        results = []
        for qd in queries:
            env = self._search_internal(
                self.config.artworks,
                _info_artworks(),
                ["title", "artist_title", "artist_display", "medium_display", "department_title", "place_of_origin"],
                {"title": 10, "artist_title": 5, "artist_display": 5, "medium_display": 2, "department_title": 1,
                 "place_of_origin": 1},
                qd.get("q"),
                qd.get("query"),
                qd.get("fields"),
                qd.get("sort"),
                qd.get("facets"),
                qd.get("size", 10),
                qd.get("from_", qd.get("from", 0)),
                record=False,
            )
            if isinstance(env, dict) and "error" in env:
                return env
            results.append(env)
        return results

    # -- AIC API client: IIIF ---------------------------------------------- #
    def _derive_image_id(self, art: Artwork) -> str:
        if art.image_id:
            return art.image_id
        h = hashlib.md5(f"artwork:{art.id}".encode("utf-8")).hexdigest()
        return f"{h[0:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:32]}"

    def _artwork_by_image_id(self, identifier: str) -> Optional[Artwork]:
        for art in self.config.artworks.values():
            if art.image_id == identifier or identifier in art.alt_image_ids or self._derive_image_id(art) == identifier:
                return art
        return None

    def _manifest_for(self, art: Artwork) -> dict:
        image_id = self._derive_image_id(art)
        width = art.thumbnail.width if art.thumbnail else 843
        height = art.thumbnail.height if art.thumbnail else 843
        iiif = self.config.iiif_url
        canvas_id = f"{iiif}/{image_id}/canvas/p1"
        return {
            "@context": "http://iiif.io/api/presentation/2/context.json",
            "@id": f"{iiif}/{image_id}/manifest",
            "@type": "sc:Manifest",
            "label": art.title or "",
            "sequences": [
                {
                    "@type": "sc:Sequence",
                    "canvases": [
                        {
                            "@id": canvas_id,
                            "@type": "sc:Canvas",
                            "label": art.title or "",
                            "width": width,
                            "height": height,
                            "images": [
                                {
                                    "@type": "oa:Annotation",
                                    "motivation": "sc:painting",
                                    "resource": {
                                        "@id": f"{iiif}/{image_id}/full/843,/0/default.jpg",
                                        "@type": "dctypes:Image",
                                        "format": "image/jpeg",
                                        "width": 843,
                                        "height": 843,
                                        "service": {
                                            "@context": "http://iiif.io/api/image/2/context.json",
                                            "@id": f"{iiif}/{image_id}",
                                            "profile": "http://iiif.io/api/image/2/level2.json",
                                        },
                                    },
                                    "on": canvas_id,
                                }
                            ],
                        }
                    ],
                }
            ],
        }

    @tool
    def aic_get_manifest(self, artwork_id: int = None) -> dict:
        """Obtain the IIIF Presentation API 2.0 manifest for an artwork.

        Args:
            artwork_id: Artwork identifier.

        Returns:
            Raw IIIF manifest JSON.
        """
        aid = self._coerce_id(artwork_id)
        if aid is None or aid < 0:
            return self._error("ApiError", 400, "Bad Request")
        if aid not in self.config.artworks:
            return self._error("ApiError", 404, "Not Found")
        self._record_request()
        return self._manifest_for(self.config.artworks[aid])

    @tool
    def aic_iiif_url(
        self,
        image_id: str = None,
        region: str = "full",
        size: str = "843,",
        rotation: int = 0,
        quality: str = "default",
        fmt: str = "jpg",
    ) -> str:
        """Build a IIIF Image API 2.0 URL from config.iiif_url.

        Args:
            image_id: IIIF image identifier UUID; when omitted, the preferred
                image of the lowest-id artwork is used.
            region: IIIF region parameter.
            size: IIIF size parameter (e.g. '843,' or an int pixel size).
            rotation: Rotation in degrees.
            quality: IIIF quality parameter.
            fmt: Output format.

        Returns:
            The composed IIIF image URL.
        """
        if image_id is None or (isinstance(image_id, str) and not image_id.strip()):
            art = next(iter(sorted(self.config.artworks.values(), key=lambda a: a.id)), None)
            if art is not None:
                image_id = art.image_id or self._derive_image_id(art)
        if not isinstance(image_id, str) or not image_id.strip():
            return self._error("ValueError", message="invalid image_id")
        if isinstance(size, int) and not isinstance(size, bool):
            size = "%d," % size
        if not isinstance(region, str) or not isinstance(size, str) or not isinstance(quality, str) or not isinstance(fmt, str):
            return self._error("ValueError", message="invalid image_id")
        try:
            rot = int(rotation)
        except (TypeError, ValueError):
            return self._error("ValueError", message="invalid image_id")
        return f"{self.config.iiif_url}/{image_id}/{region}/{size}/{rot}/{quality}.{fmt}"

    # -- image generation / caching ---------------------------------------- #
    def _make_image(self, identifier: str, size: int):
        seed = int(hashlib.md5(identifier.encode("utf-8")).hexdigest(), 16)
        rng = random.Random(seed)
        img = Image.new("RGB", (size, size))
        draw = ImageDraw.Draw(img)
        c1 = (rng.randint(0, 255), rng.randint(0, 255), rng.randint(0, 255))
        c2 = (rng.randint(0, 255), rng.randint(0, 255), rng.randint(0, 255))
        for y in range(size):
            t = y / max(size - 1, 1)
            color = tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))
            draw.line([(0, y), (size - 1, y)], fill=color)
        for _ in range(rng.randint(3, 8)):
            r = rng.randint(max(2, size // 20), max(3, size // 5))
            x = rng.randint(0, size - 1)
            y = rng.randint(0, size - 1)
            color = (rng.randint(0, 255), rng.randint(0, 255), rng.randint(0, 255))
            draw.ellipse([x - r, y - r, x + r, y + r], fill=color)
        return img

    def _store_image(self, key: str, img, warned: bool) -> ImageCacheEntry:
        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="JPEG", quality=88)
        entry = ImageCacheEntry(
            key=key,
            image_b64=base64.b64encode(buf.getvalue()).decode("ascii"),
            width=img.width,
            height=img.height,
            format="JPEG",
            warned=warned,
        )
        self.config.image_cache[key] = entry
        return entry

    @staticmethod
    def _decode_image(entry: ImageCacheEntry):
        buf = io.BytesIO(base64.b64decode(entry.image_b64))
        img = Image.open(buf)
        img.load()
        return img

    def _extract_identifier_from_url(self, url: str) -> str:
        prefix = self.config.iiif_url.rstrip("/") + "/"
        if url.startswith(prefix):
            return url[len(prefix):].split("/")[0]
        from urllib.parse import urlparse

        parsed = urlparse(url)
        segs = [s for s in parsed.path.split("/") if s]
        if segs:
            return segs[0]
        return url

    @tool
    def aic_fetch_image(self, image_id_or_url: str = None, size: int = 843):
        """Fetch (or generate deterministically) an artwork image as a PIL.Image.

        Args:
            image_id_or_url: IIIF image_id or a full IIIF image URL.
            size: Pixel size for the IIIF size parameter.

        Returns:
            A PIL.Image object.
        """
        if not isinstance(image_id_or_url, str) or not image_id_or_url.strip():
            return self._error("ApiError", 404, "Image Not Found")
        if not isinstance(size, int) or isinstance(size, bool) or size <= 0 or size > 5000:
            return self._error("ApiError", 404, "Image Not Found")
        if image_id_or_url.startswith("http"):
            url = image_id_or_url
            identifier = self._extract_identifier_from_url(url)
            key = f"url:{url}"
        else:
            identifier = image_id_or_url
            key = f"{identifier}:{size}"
        if key in self.config.image_cache:
            return self._decode_image(self.config.image_cache[key])
        self._record_request()
        art = self._artwork_by_image_id(identifier)
        img = self._make_image(identifier, size)
        warned = False
        if art is not None and not art.is_public_domain:
            warned = True
            msg = f"warning: image for artwork {art.id} is not in the public domain"
            if msg not in self.config.warnings:
                self.config.warnings.append(msg)
        entry = self._store_image(key, img, warned)
        return self._decode_image(entry)

    # -- data-science & generative helpers --------------------------------- #
    @tool
    def aic_to_dataframe(self, records: list = None, index: str = "id"):
        """Normalize a list of record dicts into a pandas DataFrame.

        Args:
            records: List of record dicts from an API data field.
            index: Column to use as the DataFrame index.

        Returns:
            A pandas.DataFrame.
        """
        if not isinstance(records, list) or not all(isinstance(r, dict) for r in records):
            return self._error("ValueError", message="records must be a list of dicts")
        df = pd.json_normalize(records)
        if index and index in df.columns:
            df = df.set_index(index)
        return df

    @tool
    def aic_facet_table(self, aggregations: dict = None):
        """Convert a search response aggregations block into a tidy DataFrame.

        Args:
            aggregations: The aggregations block from an AIC search response.

        Returns:
            A pandas.DataFrame with columns (field, key, doc_count).
        """
        if not isinstance(aggregations, dict):
            return self._error("ValueError", message="aggregations must be a dict")
        rows = []
        for field, agg in aggregations.items():
            if not isinstance(agg, dict):
                continue
            for b in agg.get("buckets", []):
                if not isinstance(b, dict):
                    continue
                rows.append({"field": field, "key": b.get("key"), "doc_count": b.get("doc_count", 0)})
        df = pd.DataFrame(rows, columns=["field", "key", "doc_count"])
        if not df.empty:
            df = df.sort_values(["doc_count", "key"], ascending=[False, True]).reset_index(drop=True)
        return df

    def _parse_provenance_clause(self, index: int, raw: str) -> dict:
        year: Optional[int] = None
        m = re.search(r"c\.?\s*(\d{3,4})\b", raw)
        if m:
            year = int(m.group(1))
        else:
            matches = list(re.finditer(r"\b(1[5-9]\d{2}|20[0-2]\d)\b", raw))
            if matches:
                year = int(matches[-1].group(0))
            else:
                m = re.search(r"\b(\d{2})xx\b", raw, re.IGNORECASE)
                if m:
                    year = int(m.group(1)) * 100

        method: Optional[str] = None
        party: Optional[str] = None
        lower = raw.lower()
        for kw in _METHOD_KEYWORDS:
            idx = lower.find(kw)
            if idx != -1:
                method = kw
                rest = raw[idx + len(kw):]
                m_to = re.search(r"\bto\b", rest)
                if m_to:
                    party = rest[m_to.end():].strip()
                    party = party.split(",")[0].strip()
                    party = party.rstrip(".;")
                    if len(party) > 80:
                        party = party[:80]
                break

        place: Optional[str] = None
        best: Optional[Tuple[int, str]] = None
        for city in sorted({p.title for p in self.config.places.values()}):
            for m in re.finditer(r"\b" + re.escape(city) + r"\b", raw, re.IGNORECASE):
                if best is None or m.start() > best[0]:
                    best = (m.start(), city)
        if best is not None:
            place = best[1]

        note: Optional[str] = None
        m = re.search(r"\[([^\]]+)\]", raw)
        if m:
            note = m.group(1)

        return {
            "index": index,
            "raw": raw,
            "party": party,
            "place": place,
            "year": year,
            "method": method,
            "note": note,
        }

    @tool
    def aic_provenance_parse(self, provenance_text: str = None) -> list:
        """Parse house-style provenance_text into structured chronological events.

        Args:
            provenance_text: Free-form provenance_text from an artwork record.

        Returns:
            List of event dicts with index, raw, party, place, year, method, note.
        """
        if not isinstance(provenance_text, str):
            return self._error("ValueError", message="provenance_text must be a string")
        clauses = re.split(r"[;\n]+", provenance_text)
        events = []
        for i, clause in enumerate(clauses):
            raw = clause.strip()
            if not raw:
                continue
            events.append(self._parse_provenance_clause(i, raw))
        return events

    @tool
    def aic_palette(self, image_or_url: Union[str, dict, list, int, float, bool, None] = None, n_colors: int = 5) -> list:
        """Extract dominant colors from an artwork image.

        Args:
            image_or_url: PIL.Image, image_id, or full IIIF URL.
            n_colors: Number of palette colors to extract.

        Returns:
            List of dicts with rgb, hex, and proportion.
        """
        if not isinstance(n_colors, int) or isinstance(n_colors, bool) or n_colors < 1 or n_colors > 32:
            return self._error("ValueError", message="invalid image")
        img = None
        if isinstance(image_or_url, str) and image_or_url.strip():
            fetched = self.aic_fetch_image(image_or_url, 400)
            if isinstance(fetched, dict) and "error" in fetched:
                return self._error("ValueError", message="invalid image")
            img = fetched
        elif isinstance(image_or_url, Image.Image):
            img = image_or_url
        if img is None:
            return self._error("ValueError", message="invalid image")
        img = img.convert("RGB")
        q = img.quantize(colors=n_colors, method=Image.MEDIANCUT)
        palette = q.getpalette()
        colors_counts = q.getcolors(maxcolors=q.size[0] * q.size[1])
        total = sum(c for c, _ in colors_counts) or 1
        result = []
        for count, idx in sorted(colors_counts, key=lambda t: (-t[0], t[1])):
            rgb = tuple(palette[idx * 3: idx * 3 + 3])
            result.append({
                "rgb": [rgb[0], rgb[1], rgb[2]],
                "hex": "#%02x%02x%02x" % rgb,
                "proportion": round(count / total, 3),
            })
        return result

    @tool
    def aic_montage(self, images: list = None, cols: int = 4, size: list = None, titles: list = None):
        """Build a grid montage of artwork thumbnails with optional titles.

        Args:
            images: List of PIL.Image objects, IIIF image identifiers, IIIF
                URLs, or dicts carrying an image_id/url/id key. When omitted,
                thumbnails for the lowest-id artworks are used.
            cols: Number of grid columns.
            size: Resize dimensions for each tile, e.g. [400, 400].
            titles: Optional titles for each image.

        Returns:
            Dict with mime, base64 PNG data, dimensions, and tile metadata.
        """
        if size is None:
            size = [400, 400]
        if not isinstance(cols, int) or isinstance(cols, bool) or cols < 1:
            cols = 1
        if not (
            isinstance(size, (list, tuple))
            and len(size) == 2
            and all(isinstance(v, int) and v > 0 for v in size)
        ):
            return self._error("ValueError", message="images must be a non-empty list of PIL images")
        tile_w, tile_h = int(size[0]), int(size[1])
        if images is None:
            images = []
            for art in sorted(self.config.artworks.values(), key=lambda a: a.id):
                images.append(art.image_id or self._derive_image_id(art))
                if len(images) >= 4:
                    break
        if not isinstance(images, list) or not images:
            return self._error("ValueError", message="images must be a non-empty list of PIL images")
        refs = []
        for item in images:
            if isinstance(item, Image.Image):
                refs.append(("image", item))
            elif isinstance(item, str) and item.strip():
                refs.append(("ref", item.strip()))
            elif isinstance(item, dict):
                ref = item.get("image_id")
                if not isinstance(ref, str) or not ref.strip():
                    ref = item.get("url")
                if not isinstance(ref, str) or not ref.strip():
                    ref = item.get("id")
                if isinstance(ref, str) and ref.strip():
                    refs.append(("ref", ref.strip()))
                else:
                    return self._error("ValueError", message="images must be a non-empty list of PIL images")
            else:
                return self._error("ValueError", message="images must be a non-empty list of PIL images")
        resolved = []
        fetch_size = max(1, min(tile_w, tile_h))
        for kind, val in refs:
            if kind == "image":
                resolved.append(val)
            else:
                fetched = self.aic_fetch_image(val, fetch_size)
                if isinstance(fetched, dict) and "error" in fetched:
                    return self._error("ValueError", message="images must be a non-empty list of PIL images")
                resolved.append(fetched)
        images = resolved
        title_h = 26 if titles is not None else 0
        if titles is not None and len(titles) != len(images):
            titles = None
        rows = (len(images) + cols - 1) // cols
        canvas = Image.new("RGB", (cols * tile_w, rows * tile_h), "white")
        draw = ImageDraw.Draw(canvas)
        font = ImageFont.load_default()
        for i, img in enumerate(images):
            col = i % cols
            row = i // cols
            x0 = col * tile_w
            y0 = row * tile_h
            content_h = tile_h - title_h
            thumb = img.convert("RGB").resize((tile_w, content_h), _RESAMPLE)
            canvas.paste(thumb, (x0, y0 + title_h))
            if titles is not None:
                text = titles[i]
                max_chars = max(1, tile_w // 7)
                if len(text) > max_chars:
                    text = text[: max_chars - 1] + "\u2026"
                draw.text((x0 + 4, y0 + 4), text, fill="black", font=font)
        buf = io.BytesIO()
        canvas.convert("RGB").save(buf, format="PNG")
        return {
            "mime": "image/png",
            "data": base64.b64encode(buf.getvalue()).decode("ascii"),
            "width": cols * tile_w,
            "height": rows * tile_h,
            "tiles": len(images),
            "cols": cols,
            "rows": rows,
        }

    @staticmethod
    def _rgb_from_color(c) -> Optional[Tuple[int, int, int]]:
        if isinstance(c, dict):
            if "rgb" in c and isinstance(c["rgb"], (list, tuple)) and len(c["rgb"]) >= 3:
                return tuple(int(x) for x in c["rgb"][:3])
            if "hex" in c and isinstance(c["hex"], str):
                h = c["hex"].lstrip("#")
                if re.fullmatch(r"[0-9a-fA-F]{6}", h):
                    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
        if isinstance(c, (list, tuple)) and len(c) >= 3:
            return tuple(int(x) for x in c[:3])
        return None

    @tool
    def aic_pattern(self, palette: list = None, style: str = "stripes", size: list = None, seed: int = 0):
        """Render a deterministic palette-driven generative pattern.

        Args:
            palette: Palette list from aic_palette (dicts, tuples, or hex strings).
            style: Pattern style: stripes, mosaic, diamond, or circles.
            size: Output dimensions, e.g. [800, 800].
            seed: Random seed for deterministic output.

        Returns:
            One PIL.Image.
        """
        if size is None:
            size = [800, 800]
        if style not in ("stripes", "mosaic", "diamond", "circles"):
            return self._error("ValueError", message="unsupported style")
        if not isinstance(palette, list) or not palette:
            return self._error("ValueError", message="unsupported style")
        if not (
            isinstance(size, (list, tuple))
            and len(size) == 2
            and all(isinstance(v, int) and v > 0 for v in size)
        ):
            return self._error("ValueError", message="unsupported style")
        colors = []
        for c in palette:
            rgb = self._rgb_from_color(c)
            if rgb is not None:
                colors.append(rgb)
        if not colors:
            return self._error("ValueError", message="unsupported style")
        w, h = int(size[0]), int(size[1])
        rng = random.Random(seed)
        img = Image.new("RGB", (w, h), "white")
        draw = ImageDraw.Draw(img)
        n_colors = len(colors)

        if style == "stripes":
            x = 0
            while x < w:
                sw = rng.randint(max(1, w // 40), max(1, w // 6))
                color = colors[rng.randrange(n_colors)]
                draw.rectangle([x, 0, min(x + sw, w) - 1, h - 1], fill=color)
                x += sw
        elif style == "mosaic":
            cell = max(8, min(w, h) // 10)
            for y in range(0, h, cell):
                for x in range(0, w, cell):
                    color = colors[rng.randrange(n_colors)]
                    draw.rectangle([x, y, min(x + cell - 1, w - 1), min(y + cell - 1, h - 1)], fill=color)
        elif style == "diamond":
            n = max(6, (w * h) // 4000)
            for _ in range(n):
                cx = rng.randint(0, w - 1)
                cy = rng.randint(0, h - 1)
                r = rng.randint(max(4, min(w, h) // 20), max(8, min(w, h) // 3))
                color = colors[rng.randrange(n_colors)]
                draw.polygon([(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)], fill=color)
        else:  # circles
            n = max(6, (w * h) // 3000)
            for _ in range(n):
                cx = rng.randint(0, w - 1)
                cy = rng.randint(0, h - 1)
                r = rng.randint(max(2, min(w, h) // 30), max(8, min(w, h) // 4))
                color = colors[rng.randrange(n_colors)]
                draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=color)
        return img

    @tool
    def aic_show(self, obj: Union[str, dict, list, int, float, bool, None] = None, title: str = None):
        """Display a PIL.Image, matplotlib figure, plotly figure, DataFrame, or
        any JSON-serializable value inline.

        Args:
            obj: Object to display.
            title: Optional display title.

        Returns:
            Dict with displayed flag, mime type, and display index.
        """
        d = self._display_dict(obj, title)
        if d is None:
            return self._error("TypeError", message="unsupported object type")
        self.config.displays.append(d)
        return {"displayed": True, "mime": d["mime"], "index": len(self.config.displays) - 1}

    def _display_dict(self, obj, title: str = None) -> Optional[dict]:
        if isinstance(obj, Image.Image):
            buf = io.BytesIO()
            obj.convert("RGB").save(buf, format="PNG")
            return {"mime": "image/png", "data": base64.b64encode(buf.getvalue()).decode("ascii")}
        if hasattr(obj, "savefig") and hasattr(obj, "canvas"):  # matplotlib Figure
            try:
                buf = io.BytesIO()
                obj.savefig(buf, format="png", bbox_inches="tight")
                return {"mime": "image/png", "data": base64.b64encode(buf.getvalue()).decode("ascii")}
            except Exception:
                pass
        if hasattr(obj, "to_dict") and hasattr(obj, "to_html"):  # pandas DataFrame
            html = obj.to_html()
            if title:
                html = f"<h3>{title}</h3>" + html
            return {"mime": "text/html", "data": html}
        if hasattr(obj, "to_json"):  # plotly Figure
            try:
                return {"mime": "application/vnd.plotly.v1+json", "data": obj.to_json()}
            except Exception:
                pass
        if isinstance(obj, dict) and isinstance(obj.get("mime"), str) and isinstance(obj.get("data"), str):
            return {"mime": obj["mime"], "data": obj["data"]}
        if obj is None:
            return {"mime": "text/plain", "data": ""}
        if isinstance(obj, (str, int, float, bool)):
            return {"mime": "text/plain", "data": str(obj)}
        if isinstance(obj, (dict, list)):
            try:
                payload = json.dumps(obj, indent=2, default=str)
            except Exception:
                payload = repr(obj)
            if title:
                payload = title + "\n" + payload
            return {"mime": "text/plain", "data": payload}
        return None

    # -- notebook substrate ------------------------------------------------ #
    def _normalize_path(self, path) -> Optional[str]:
        if not isinstance(path, str):
            return None
        p = path.strip().replace("\\", "/").lstrip("/").rstrip("/")
        if p in ("", ".", ".."):
            return None
        if p.startswith("../") or "/../" in p or p.endswith("/.."):
            return None
        if ":" in p:
            return None
        return p

    @tool
    def list_files(self, path: str = ".") -> dict:
        """List files and directories in the notebook workspace.

        Args:
            path: Workspace-relative directory path to list.

        Returns:
            Dict with a sorted files list.
        """
        if path in (".", "./"):
            norm = "."
        else:
            norm = self._normalize_path(path)
        if norm is None:
            return self._error("IOError", message="path not found")
        if norm == ".":
            prefix = ""
        else:
            if norm in self.config.files:
                return self._error("IOError", message="path not found")
            prefix = norm + "/"
            if not any(p.startswith(prefix) for p in self.config.files):
                return self._error("IOError", message="path not found")
        entries = set()
        for p in self.config.files:
            if prefix and not p.startswith(prefix):
                continue
            rel = p[len(prefix):]
            if "/" in rel:
                entries.add(rel.split("/", 1)[0] + "/")
            else:
                entries.add(rel)
        return {"files": sorted(entries)}

    @tool
    def read_file(self, path: str = None) -> dict:
        """Read a UTF-8 text file from the workspace.

        Args:
            path: Workspace-relative file path to read.

        Returns:
            Dict with the file content.
        """
        norm = self._normalize_path(path)
        if norm is None or norm not in self.config.files:
            return self._error("IOError", message="file not found or not UTF-8")
        return {"content": self.config.files[norm].content}

    @staticmethod
    def _looks_binary(content: str) -> bool:
        stripped = re.sub(r"\s+", "", content)
        if not stripped or len(stripped) % 4 != 0:
            return False
        if not re.fullmatch(r"[A-Za-z0-9+/=]+", stripped):
            return False
        try:
            data = base64.b64decode(stripped, validate=True)
        except Exception:
            return False
        return (
            data.startswith(b"\x89PNG")
            or data.startswith(b"\xff\xd8\xff")
            or data.startswith(b"GIF8")
        )

    @tool
    def write_file(self, path: str = None, content: str = None, append: bool = False) -> dict:
        """Persist a text, JSON, CSV, or base64-encoded PNG file in the workspace.

        Args:
            path: Workspace-relative file path to write.
            content: File content: text, JSON, CSV, or base64-encoded PNG.
            append: If true, append to the file; otherwise overwrite or create it.

        Returns:
            Dict with the written path and append flag.
        """
        norm = self._normalize_path(path)
        if norm is None or not isinstance(content, str):
            return self._error("IOError", message="invalid path or undecodable content")
        if append:
            old = self.config.files.get(norm, WorkspaceFile(path=norm, content="")).content
            new_content = old + content
        else:
            new_content = content
        self.config.files[norm] = WorkspaceFile(path=norm, content=new_content)
        return {"written": norm, "append": bool(append)}

    def _materialize_workspace(self, workspace: str) -> None:
        for path, wf in self.config.files.items():
            target = os.path.join(workspace, path)
            dirname = os.path.dirname(target)
            if dirname:
                os.makedirs(dirname, exist_ok=True)
            if self._looks_binary(wf.content):
                with open(target, "wb") as f:
                    f.write(base64.b64decode(re.sub(r"\s+", "", wf.content)))
            else:
                with open(target, "w", encoding="utf-8") as f:
                    f.write(wf.content)

    def _sync_workspace(self, workspace: str) -> None:
        synced: Dict[str, WorkspaceFile] = {}
        for root, _dirs, files in os.walk(workspace):
            for fn in files:
                full = os.path.join(root, fn)
                rel = os.path.relpath(full, workspace).replace(os.sep, "/")
                with open(full, "rb") as f:
                    data = f.read()
                try:
                    text = data.decode("utf-8")
                except UnicodeDecodeError:
                    text = base64.b64encode(data).decode("ascii")
                synced[rel] = WorkspaceFile(path=rel, content=text)
        self.config.files = synced

    @staticmethod
    def _sanitize_kernel(namespace: dict) -> Dict[str, KernelValue]:
        result: Dict[str, KernelValue] = {}
        for k, v in namespace.items():
            if k.startswith("__") or k == "display":
                continue
            if isinstance(v, (str, int, float, bool)):
                result[k] = v
            elif isinstance(v, list) and all(isinstance(x, (str, int, float, bool, type(None))) for x in v):
                result[k] = v
            elif isinstance(v, dict) and all(
                isinstance(x, str) and isinstance(y, (str, int, float, bool, type(None)))
                for x, y in v.items()
            ):
                result[k] = v
        return result

    @tool
    def run_python(self, code: str = None) -> dict:
        """Execute Python code in the Jupyter kernel.

        Args:
            code: Python source code to execute.

        Returns:
            Dict with stdout, stderr, and displays.
        """
        if not isinstance(code, str):
            return self._error("TypeError", message="code must be a string")
        self.config.displays = []
        workspace = tempfile.mkdtemp(prefix="aic_workspace_")
        namespace: dict = {"__name__": "__main__", "__builtins__": __builtins__}
        namespace["pd"] = pd
        try:
            import numpy as _np

            namespace["np"] = _np
        except Exception:
            pass
        try:
            import matplotlib

            matplotlib.use("Agg")
            import matplotlib.pyplot as _plt

            namespace["plt"] = _plt
            namespace["matplotlib"] = matplotlib
        except Exception:
            pass
        for _mod_name in ("requests", "sklearn", "networkx", "IPython", "ipywidgets", "plotly"):
            try:
                _mod = __import__(_mod_name)
                namespace[_mod_name] = _mod
            except Exception:
                pass
        for _name in (
            "aic_get_artwork", "aic_get_artworks", "aic_search_artworks",
            "aic_get_agent", "aic_search_agents", "aic_get_place", "aic_search_places",
            "aic_get_exhibition", "aic_search_exhibitions", "aic_autocomplete",
            "aic_autosuggest", "aic_msearch", "aic_get_manifest", "aic_iiif_url",
            "aic_fetch_image", "aic_to_dataframe", "aic_facet_table",
            "aic_provenance_parse", "aic_palette", "aic_montage", "aic_pattern",
            "aic_show", "list_files", "read_file", "write_file",
        ):
            namespace[_name] = getattr(self, _name)

        def _kernel_display(obj) -> None:
            d = self._display_dict(obj)
            if d is not None:
                self.config.displays.append(d)

        namespace["display"] = _kernel_display
        namespace.update(self.config.kernel_vars)

        out = io.StringIO()
        err = io.StringIO()
        old_cwd = os.getcwd()
        try:
            os.makedirs(workspace, exist_ok=True)
            self._materialize_workspace(workspace)
            os.chdir(workspace)
            try:
                with redirect_stdout(out), redirect_stderr(err):
                    exec(compile(code, "<run_python>", "exec"), namespace)
            except Exception:
                err.write(traceback.format_exc())
            finally:
                os.chdir(old_cwd)
            self._sync_workspace(workspace)
        finally:
            shutil.rmtree(workspace, ignore_errors=True)

        try:
            import matplotlib.pyplot as _plt

            for _n in _plt.get_fignums():
                fig = _plt.figure(_n)
                d = self._display_dict(fig)
                if d is not None:
                    self.config.displays.append(d)
            _plt.close("all")
        except Exception:
            pass

        self.config.kernel_vars = self._sanitize_kernel(namespace)
        return {"stdout": out.getvalue(), "stderr": err.getvalue(), "displays": self.config.displays}


TOOL_CLASS = AICArtLab
