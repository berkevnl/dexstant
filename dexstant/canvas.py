"""Saydam zemine yumuşak kenarlı çizim (Windows GDI+). Çizilmeyen her piksel tamamen saydamdır."""
import ctypes
import struct
import uuid
from ctypes import byref, c_float, c_int, c_uint, c_void_p, wintypes

gdip, gdi32, user32 = ctypes.WinDLL("gdiplus"), ctypes.WinDLL("gdi32"), ctypes.WinDLL("user32")
P = c_void_p
for lib, name, args in (
    (gdip, "GdiplusStartup", [P, P, P]), (gdip, "GdipCreateBitmapFromScan0", [c_int, c_int, c_int, c_int, P, P]), (gdip, "GdipGetImageGraphicsContext", [P, P]),
    (gdip, "GdipSetSmoothingMode", [P, c_int]), (gdip, "GdipCreatePen1", [c_uint, c_float, c_int, P]), (gdip, "GdipSetPenLineCap197819", [P, c_int, c_int, c_int]),
    (gdip, "GdipSetPenLineJoin", [P, c_int]), (gdip, "GdipDrawLines", [P, P, P, c_int]), (gdip, "GdipCreateSolidFill", [c_uint, P]), (gdip, "GdipCreatePath", [c_int, P]),
    (gdip, "GdipAddPathArc", [P] + [c_float] * 6), (gdip, "GdipClosePathFigure", [P]), (gdip, "GdipFillPath", [P, P, P]), (gdip, "GdipDrawPath", [P, P, P]),
    (gdip, "GdipCreateFontFamilyFromName", [wintypes.LPCWSTR, P, P]), (gdip, "GdipAddPathString", [P, wintypes.LPCWSTR, c_int, P, c_int, c_float, P, P]),
    (gdip, "GdipGetPathWorldBounds", [P, P, P, P]), (gdip, "GdipSetClipRect", [P] + [c_float] * 4 + [c_int]), (gdip, "GdipResetClip", [P]),
    (gdip, "GdipAddPathPolygon", [P, P, c_int]), (gdip, "GdipCreateLineBrush", [P, P, c_uint, c_uint, c_int, P]), (gdip, "GdipSetLinePresetBlend", [P, P, P, c_int]),
    (gdip, "GdipDeletePath", [P]), (gdip, "GdipDeletePen", [P]), (gdip, "GdipDeleteBrush", [P]), (gdip, "GdipDeleteGraphics", [P]), (gdip, "GdipDisposeImage", [P]),
):
    getattr(lib, name).argtypes = args
gdi32.CreateDIBSection.restype = gdi32.CreateCompatibleDC.restype = gdi32.SelectObject.restype = P
gdi32.CreateDIBSection.argtypes, gdi32.CreateCompatibleDC.argtypes = [P, P, c_uint, P, P, wintypes.DWORD], [P]
gdi32.SelectObject.argtypes, gdi32.DeleteObject.argtypes, gdi32.DeleteDC.argtypes = [P, P], [P], [P]

_token = ctypes.c_size_t()
gdip.GdiplusStartup(byref(_token), byref((c_uint * 6)(1)), None)


gdip.GdipCreateBitmapFromHBITMAP.argtypes, gdip.GdipSaveImageToStream.argtypes = [P, P, P], [P, P, P, P]
_shlwapi = ctypes.WinDLL("shlwapi")
_shlwapi.SHCreateMemStream.restype, _shlwapi.SHCreateMemStream.argtypes = P, [P, c_uint]
_shlwapi.IStream_Size.argtypes, _shlwapi.IStream_Reset.argtypes, _shlwapi.IStream_Read.argtypes = [P, P], [P], [P, P, c_uint]
_shlwapi.IUnknown_AtomicRelease.argtypes = [P]
_JPEG = uuid.UUID("557cf401-1a04-11d3-9a73-0000f81ef32e").bytes_le
_QUALITY = uuid.UUID("1d5be4b5-fa4a-452d-9cdd-5db35105e7eb").bytes_le


def jpeg(bitmap, quality=85) -> bytes:
    """GDI bit eşleminin JPEG hâli. PNG'nin yaklaşık yedide biri: modele daha çabuk gider, yazılar okunur kalır."""
    image, value = P(), c_uint(quality)
    if gdip.GdipCreateBitmapFromHBITMAP(bitmap, None, byref(image)):
        raise OSError("görüntü alınamadı")
    stream = P(_shlwapi.SHCreateMemStream(None, 0))
    try:
        options = struct.pack("<I4x16sIIQ", 1, _QUALITY, 1, 4, ctypes.addressof(value))
        size = ctypes.c_uint64()
        if gdip.GdipSaveImageToStream(image, stream, _JPEG, options) or _shlwapi.IStream_Size(stream, byref(size)) or _shlwapi.IStream_Reset(stream):
            raise OSError("görüntü alınamadı")
        out = ctypes.create_string_buffer(size.value)
        if _shlwapi.IStream_Read(stream, out, size.value):
            raise OSError("görüntü alınamadı")
        return out.raw
    finally:
        gdip.GdipDisposeImage(image)
        _shlwapi.IUnknown_AtomicRelease(byref(stream))


class _RectF(ctypes.Structure):
    _fields_ = [("x", c_float), ("y", c_float), ("w", c_float), ("h", c_float)]


def _family(*names):
    f = P()
    for n in names:
        if gdip.GdipCreateFontFamilyFromName(n, None, byref(f)) == 0:
            return f
    raise OSError("yazı tipi yok")


FONTS = {"arayüz": _family("Segoe UI Variable Text", "Segoe UI", "Arial"), "kalem": _family("Bahnschrift", "Segoe UI", "Arial")}


def _text_path(text, size, font):
    path = P()
    gdip.GdipCreatePath(0, byref(path))
    gdip.GdipAddPathString(path, text, -1, FONTS[font], 0, size, byref(_RectF(0, 0, 0, 0)), None)
    return path


def text_width(text, size, font="arayüz") -> float:
    path, r = _text_path(text, size, font), _RectF()
    gdip.GdipGetPathWorldBounds(path, byref(r), None, None)
    gdip.GdipDeletePath(path)
    return r.x + r.w


def fit(text, size, width, font="arayüz") -> str:
    """Sığmayan metni üç noktayla kısaltır."""
    text = " ".join(text.split())
    if text_width(text, size, font) <= width:
        return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        lo, hi = (mid, hi) if text_width(text[:mid].rstrip() + "…", size, font) <= width else (lo, mid - 1)
    return text[:lo].rstrip() + "…"


def wrap(text, size, width, lines=3, font="arayüz") -> list[str]:
    """Metni en çok bu kadar satıra böler; sığmayan son satır üç noktayla biter."""
    words, out = text.split(), []
    while words and len(out) < lines - 1:
        n = 1
        while n < len(words) and text_width(" ".join(words[:n + 1]), size, font) <= width:
            n += 1
        out.append(fit(" ".join(words[:n]), size, width, font))
        words = words[n:]
    return [*out, fit(" ".join(words), size, width, font)] if words or not out else out


class Canvas:
    """Renkler 0xAARRGGBB."""

    def __init__(self, w, h):
        self.w, self.h = max(1, int(w)), max(1, int(h))
        head = (c_int * 10)(40, self.w, -self.h, 1 | 32 << 16)
        self.bits = P()
        self.dc = gdi32.CreateCompatibleDC(None)
        self.dib = gdi32.CreateDIBSection(self.dc, byref(head), 0, byref(self.bits), None, 0)
        if not self.dib:
            raise OSError("çizim alanı ayrılamadı")
        self._old = gdi32.SelectObject(self.dc, self.dib)
        self.image, self.g = P(), P()
        gdip.GdipCreateBitmapFromScan0(self.w, self.h, self.w * 4, 0xE200B, self.bits, byref(self.image))
        gdip.GdipGetImageGraphicsContext(self.image, byref(self.g))
        gdip.GdipSetSmoothingMode(self.g, 4)

    def close(self):
        gdip.GdipDeleteGraphics(self.g)
        gdip.GdipDisposeImage(self.image)
        gdi32.SelectObject(self.dc, self._old)
        gdi32.DeleteObject(self.dib)
        gdi32.DeleteDC(self.dc)

    def clear(self):
        ctypes.memset(self.bits, 0, self.w * self.h * 4)

    def alpha(self, x, y) -> int:
        return (ctypes.c_ubyte * 4).from_address(self.bits.value + (y * self.w + x) * 4)[3]

    def line(self, points, color, width):
        if len(points) == 1:
            points = [points[0], (points[0][0] + 0.1, points[0][1])]
        pen = P()
        gdip.GdipCreatePen1(color, width, 2, byref(pen))
        gdip.GdipSetPenLineCap197819(pen, 2, 2, 2)
        gdip.GdipSetPenLineJoin(pen, 2)
        flat = (c_float * (len(points) * 2))(*[v for p in points for v in p])
        gdip.GdipDrawLines(self.g, pen, flat, len(points))
        gdip.GdipDeletePen(pen)

    def _fill(self, path, color):
        brush = P()
        gdip.GdipCreateSolidFill(color, byref(brush))
        gdip.GdipFillPath(self.g, brush, path)
        gdip.GdipDeleteBrush(brush)

    def _stroke(self, path, color, width):
        pen = P()
        gdip.GdipCreatePen1(color, width, 2, byref(pen))
        gdip.GdipSetPenLineJoin(pen, 2)
        gdip.GdipDrawPath(self.g, pen, path)
        gdip.GdipDeletePen(pen)

    def shape(self, figures, color, fade=None):
        """İçi dolu şekil (logo). fade: (baş, son, pay) verilirse renk baştan sona doğru, yolun pay kadarında biter."""
        path = P()
        gdip.GdipCreatePath(1, byref(path))
        for points in figures:
            gdip.GdipAddPathPolygon(path, (c_float * (len(points) * 2))(*[v for p in points for v in p]), len(points))
        if not fade:
            self._fill(path, color)
        else:
            (x1, y1), (x2, y2), end = fade
            dx, dy, far = x2 - x1, y2 - y1, 9  # fırça şeklin dışına taşacak kadar uzatılır, yoksa Windows geçişi yineler
            brush = P()
            gdip.GdipCreateLineBrush((c_float * 2)(x1 - dx * far, y1 - dy * far), (c_float * 2)(x2 + dx * far, y2 + dy * far), color, color, 0, byref(brush))
            gdip.GdipSetLinePresetBlend(brush, (c_uint * 4)(color, color, color & 0xFFFFFF, color & 0xFFFFFF), (c_float * 4)(0, far / (2 * far + 1), (far + end) / (2 * far + 1), 1), 4)
            gdip.GdipFillPath(self.g, brush, path)
            gdip.GdipDeleteBrush(brush)
        gdip.GdipDeletePath(path)

    def round_rect(self, x, y, w, h, r, fill, border=0, border_width=1.0):
        path, d = P(), 2 * r
        gdip.GdipCreatePath(0, byref(path))
        for ax, ay, start in ((x, y, 180), (x + w - d, y, 270), (x + w - d, y + h - d, 0), (x, y + h - d, 90)):
            gdip.GdipAddPathArc(path, ax, ay, d, d, start, 90)
        gdip.GdipClosePathFigure(path)
        self._fill(path, fill)
        if border:
            self._stroke(path, border, border_width)
        gdip.GdipDeletePath(path)

    def text(self, text, x, y, size, color, font="arayüz", outline=0, outline_width=0.0, shown=1.0):
        """shown: soldan sağa ne kadarı görünsün (0-1)."""
        path = P()
        gdip.GdipCreatePath(1, byref(path))
        gdip.GdipAddPathString(path, text, -1, FONTS[font], 0, size, byref(_RectF(x, y, 0, 0)), None)
        if shown < 1:
            gdip.GdipSetClipRect(self.g, x - size, y - size, size + shown * (text_width(text, size, font) + size), size * 4, 0)
        if outline:
            self._stroke(path, outline, outline_width)
        self._fill(path, color)
        gdip.GdipResetClip(self.g)
        gdip.GdipDeletePath(path)
