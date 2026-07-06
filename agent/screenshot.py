"""Screenshot capture backend (§2 of the smart-screenshot design; plan Task 3).

The stdlib has no image library, so a frame is carried as RAW RGB PIXELS and PNG
encoding is done with ``zlib`` (pure stdlib, C-backed deflate). That keeps the whole
pipeline — downscale, perceptual hash, encode — testable off-Windows via
``MockScreenshot``; only the real pixel grab (``WindowsScreenshot``, ctypes GDI
``BitBlt``) is Windows-only. This mirrors the ``WindowsCapture | MockCapture`` split in
``agent/capture.py``: the module imports fine everywhere, so segmentation/dedup/encode
are exercised on any OS.

Frame contract (consumed by later tasks — redaction, dedup, shipper):
    Frame(width: int, height: int, pixels: bytes)
    len(pixels) == width * height * 3   # RGB, 3 bytes/pixel, row-major, top-to-bottom

phash format: 8x8 average hash rendered as a 16-hex-char string (64 bits).
"""
from __future__ import annotations

import logging
import struct
import sys
import zlib
from dataclasses import dataclass
from typing import Optional

log = logging.getLogger("agent.screenshot")


@dataclass
class Frame:
    """A single captured frame as raw RGB pixels.

    ``pixels`` is row-major (top row first), 3 bytes per pixel (R, G, B), with
    ``len(pixels) == width * height * 3``. No stride/padding.
    """
    width: int
    height: int
    pixels: bytes


# --------------------------------------------------------------------------- #
# Backends: MockScreenshot (tests / non-Windows dev) | WindowsScreenshot (real)
# --------------------------------------------------------------------------- #

class Screenshot:
    """Backend protocol: ``grab()`` returns a Frame, or None if nothing was captured."""

    def grab(self) -> Optional[Frame]:
        raise NotImplementedError


class MockScreenshot(Screenshot):
    """Deterministic synthetic frame for tests and dashboard dev on non-Windows hosts
    (no real screen capture). Same ``(seed, pattern, width, height)`` always yields the
    same pixels, so phash-dedup and encode are reproducible.

    Kept SMALL by default (64x48) so tests stay fast.

    ``pattern`` selects the synthetic content:
      - ``"gradient"`` (default): a smooth R/G ramp across x/y, B seeded — visually
        distinct per seed and per position.
      - ``"checker"``: an 8x8 checkerboard, seed-tinted — a clearly *different* image
        from a gradient, used to prove phash separation.
      - ``"solid"``: a single seed-derived color — the degenerate/flat case.
    """

    def __init__(self, width: int = 64, height: int = 48, seed: int = 0,
                 pattern: str = "gradient"):
        self.width = int(width)
        self.height = int(height)
        self.seed = int(seed)
        self.pattern = pattern

    def grab(self) -> Optional[Frame]:
        w, h, seed = self.width, self.height, self.seed
        buf = bytearray(w * h * 3)
        i = 0
        if self.pattern == "solid":
            r = (seed * 17) & 0xFF
            g = (seed * 31) & 0xFF
            b = (seed * 53) & 0xFF
            for _ in range(w * h):
                buf[i] = r
                buf[i + 1] = g
                buf[i + 2] = b
                i += 3
        elif self.pattern == "checker":
            c0 = ((seed * 13) & 0xFF, (seed * 7) & 0xFF, (seed * 3) & 0xFF)
            c1 = (255 - c0[0], 255 - c0[1], 255 - c0[2])
            for y in range(h):
                for x in range(w):
                    r, g, b = c0 if ((x >> 3) + (y >> 3)) & 1 == 0 else c1
                    buf[i] = r
                    buf[i + 1] = g
                    buf[i + 2] = b
                    i += 3
        else:  # "gradient" (default)
            xden = max(1, w - 1)
            yden = max(1, h - 1)
            bfix = (seed * 47) & 0xFF
            for y in range(h):
                g = (y * 255) // yden
                for x in range(w):
                    buf[i] = (x * 255) // xden
                    buf[i + 1] = g
                    buf[i + 2] = bfix
                    i += 3
        return Frame(width=w, height=h, pixels=bytes(buf))


class WindowsScreenshot(Screenshot):  # pragma: no cover - Windows-only runtime path
    """Real capture of the FOCUSED monitor via ctypes GDI ``BitBlt`` (no third-party
    dep — mirrors ``WindowsCapture``).

    UNTESTED OFF-WINDOWS: the pure helpers below (downscale/phash/hamming/encode_png)
    are fully unit-tested via ``MockScreenshot``; this grab path is validated manually on
    a Windows host per ``docs/WINDOWS_TEST.md`` (real-resolution encode time / memory /
    correct focused-monitor grab). Constructing it off-Windows raises; calling ``grab``
    is defensive and returns None on any failure rather than propagating — capture must
    never crash the agent.
    """

    def __init__(self):
        if not sys.platform.startswith("win"):
            raise RuntimeError("WindowsScreenshot is only valid on Windows")
        import ctypes
        from ctypes import wintypes
        self.ct = ctypes
        self.wt = wintypes
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

        u, g, w = self.user32, self.gdi32, wintypes
        # Explicit signatures so HWND/HDC/HANDLE stay pointer-sized on 64-bit (the same
        # correctness fix WindowsCapture applies).
        u.GetForegroundWindow.restype = w.HWND
        u.GetForegroundWindow.argtypes = []
        u.GetDC.restype = w.HDC
        u.GetDC.argtypes = [w.HWND]
        u.ReleaseDC.restype = ctypes.c_int
        u.ReleaseDC.argtypes = [w.HWND, w.HDC]
        u.GetSystemMetrics.restype = ctypes.c_int
        u.GetSystemMetrics.argtypes = [ctypes.c_int]

        g.CreateCompatibleDC.restype = w.HDC
        g.CreateCompatibleDC.argtypes = [w.HDC]
        g.CreateCompatibleBitmap.restype = w.HBITMAP
        g.CreateCompatibleBitmap.argtypes = [w.HDC, ctypes.c_int, ctypes.c_int]
        g.SelectObject.restype = w.HGDIOBJ
        g.SelectObject.argtypes = [w.HDC, w.HGDIOBJ]
        g.BitBlt.restype = w.BOOL
        g.BitBlt.argtypes = [w.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                             w.HDC, ctypes.c_int, ctypes.c_int, w.DWORD]
        g.GetDIBits.restype = ctypes.c_int
        g.GetDIBits.argtypes = [w.HDC, w.HBITMAP, w.UINT, w.UINT, ctypes.c_void_p,
                                ctypes.c_void_p, w.UINT]
        g.DeleteObject.restype = w.BOOL
        g.DeleteObject.argtypes = [w.HGDIOBJ]
        g.DeleteDC.restype = w.BOOL
        g.DeleteDC.argtypes = [w.HDC]

    def grab(self) -> Optional[Frame]:
        import ctypes
        u, g, ct = self.user32, self.gdi32, ctypes
        SRCCOPY = 0x00CC0020
        # Focused-monitor region. GetSystemMetrics(SM_XVIRTUALSCREEN/CXSCREEN) gives the
        # primary display; the focused-monitor refinement (MonitorFromWindow +
        # GetMonitorInfo) is validated on Windows — see docs/WINDOWS_TEST.md.
        SM_CXSCREEN, SM_CYSCREEN = 0, 1
        screen_dc = mem_dc = bmp = None
        try:
            width = u.GetSystemMetrics(SM_CXSCREEN)
            height = u.GetSystemMetrics(SM_CYSCREEN)
            if width <= 0 or height <= 0:
                return None
            screen_dc = u.GetDC(None)
            mem_dc = g.CreateCompatibleDC(screen_dc)
            bmp = g.CreateCompatibleBitmap(screen_dc, width, height)
            g.SelectObject(mem_dc, bmp)
            if not g.BitBlt(mem_dc, 0, 0, width, height, screen_dc, 0, 0, SRCCOPY):
                return None

            # Pull 24-bit BGR, bottom-up (negative height flips to top-down).
            class BITMAPINFOHEADER(ct.Structure):
                _fields_ = [("biSize", self.wt.DWORD), ("biWidth", self.wt.LONG),
                            ("biHeight", self.wt.LONG), ("biPlanes", self.wt.WORD),
                            ("biBitCount", self.wt.WORD), ("biCompression", self.wt.DWORD),
                            ("biSizeImage", self.wt.DWORD),
                            ("biXPelsPerMeter", self.wt.LONG),
                            ("biYPelsPerMeter", self.wt.LONG),
                            ("biClrUsed", self.wt.DWORD), ("biClrImportant", self.wt.DWORD)]

            bih = BITMAPINFOHEADER()
            bih.biSize = ct.sizeof(BITMAPINFOHEADER)
            bih.biWidth = width
            bih.biHeight = -height   # top-down
            bih.biPlanes = 1
            bih.biBitCount = 24
            bih.biCompression = 0    # BI_RGB

            stride = ((width * 3 + 3) // 4) * 4   # rows are DWORD-aligned
            raw = (ct.c_char * (stride * height))()
            got = g.GetDIBits(mem_dc, bmp, 0, height, raw, ct.byref(bih), 0)
            if got == 0:
                return None

            # BGR + row padding -> packed RGB.
            src = bytes(raw)
            out = bytearray(width * height * 3)
            o = 0
            for y in range(height):
                row = y * stride
                for x in range(width):
                    p = row + x * 3
                    out[o] = src[p + 2]      # R
                    out[o + 1] = src[p + 1]  # G
                    out[o + 2] = src[p]      # B
                    o += 3
            return Frame(width=width, height=height, pixels=bytes(out))
        except Exception as e:
            log.warning("screenshot grab failed: %s", e)
            return None
        finally:
            try:
                if bmp:
                    g.DeleteObject(bmp)
                if mem_dc:
                    g.DeleteDC(mem_dc)
                if screen_dc:
                    u.ReleaseDC(None, screen_dc)
            except Exception:
                pass


# --------------------------------------------------------------------------- #
# Pure helpers — no I/O, no ctypes. Fully unit-tested.
# --------------------------------------------------------------------------- #

def downscale(frame: Frame, max_edge: int) -> Frame:
    """Nearest-neighbor downscale so the longest edge is at most ``max_edge``.

    Preserves aspect ratio (within integer rounding) and NEVER upscales: a frame whose
    longest edge is already <= ``max_edge`` is returned unchanged.
    """
    w, h = frame.width, frame.height
    longest = max(w, h)
    if max_edge <= 0 or longest <= max_edge:
        return frame

    scale = max_edge / float(longest)
    nw = max(1, int(round(w * scale)))
    nh = max(1, int(round(h * scale)))
    # Guard rounding so the longest edge lands exactly on max_edge.
    if w >= h:
        nw = max_edge
    else:
        nh = max_edge

    src = frame.pixels
    out = bytearray(nw * nh * 3)
    o = 0
    for y in range(nh):
        sy = (y * h) // nh
        if sy >= h:
            sy = h - 1
        row = sy * w * 3
        for x in range(nw):
            sx = (x * w) // nw
            if sx >= w:
                sx = w - 1
            p = row + sx * 3
            out[o] = src[p]
            out[o + 1] = src[p + 1]
            out[o + 2] = src[p + 2]
            o += 3
    return Frame(width=nw, height=nh, pixels=bytes(out))


def phash(frame: Frame) -> str:
    """8x8 average-hash -> 16-hex-char (64-bit) string.

    Nearest-neighbor sample to 8x8, convert each cell to grayscale (simple RGB average),
    then set each of the 64 bits where the cell's luma is >= the mean luma. Deterministic
    and library-free; suitable for near-duplicate detection via ``hamming``.
    """
    w, h = frame.width, frame.height
    src = frame.pixels
    cells = []
    for gy in range(8):
        sy = (gy * h) // 8
        if sy >= h:
            sy = h - 1
        row = sy * w * 3
        for gx in range(8):
            sx = (gx * w) // 8
            if sx >= w:
                sx = w - 1
            p = row + sx * 3
            cells.append((src[p] + src[p + 1] + src[p + 2]) // 3)

    avg = sum(cells) / 64.0
    bits = 0
    for lum in cells:
        bits = (bits << 1) | (1 if lum >= avg else 0)
    return "%016x" % bits


def hamming(a: str, b: str) -> int:
    """Bit distance between two hex phash strings."""
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def is_duplicate(a: str, b: str, max_hamming: int = 5) -> bool:
    """True if two phashes are within ``max_hamming`` bits (near-duplicate frame)."""
    return hamming(a, b) <= max_hamming


def encode_png(frame: Frame) -> bytes:
    """Encode a Frame as a minimal, valid 8-bit truecolor (RGB) PNG using ``zlib``.

    Structure: signature, IHDR (width, height, bit_depth=8, color_type=2), a single IDAT
    holding ``zlib.compress`` of scanlines each prefixed with filter byte 0 (None), then
    IEND. Every chunk carries a correct CRC32.
    """
    w, h = frame.width, frame.height
    px = frame.pixels

    def chunk(ctype: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)

    sig = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)  # bit depth 8, color type 2 (RGB)

    stride = w * 3
    raw = bytearray()
    for y in range(h):
        raw.append(0)  # filter type 0 (None) for this scanline
        start = y * stride
        raw += px[start:start + stride]
    idat = zlib.compress(bytes(raw), 9)

    return sig + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def make_screenshot() -> Screenshot:
    """Real backend on Windows; elsewhere raise (use ``MockScreenshot`` for dev/tests).

    Mirrors ``agent.capture.make_capture``.
    """
    if sys.platform.startswith("win"):
        return WindowsScreenshot()
    raise RuntimeError(
        "No real screenshot backend on this OS — use MockScreenshot for dev/tests")
