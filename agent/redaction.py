"""Capture-time privacy safeguards (§3.3/§3.8 + agent §B).

Runs on the employee's machine BEFORE anything is buffered or sent:
  - skip known-sensitive apps entirely (password managers, banking),
  - drop window titles that look like a credential/password context,
  - strip URLs to registrable domain unless full-URL is enabled for the role.
Sensitive data therefore never leaves the device.
"""
from __future__ import annotations

import os
import sys
from typing import Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from shared import contracts as C  # noqa: E402
from agent.screenshot import Frame  # noqa: E402

SENSITIVE_APPS = {
    "keepass", "keepassxc", "1password", "1password7", "bitwarden",
    "lastpass", "dashlane", "protonpass",
}

SENSITIVE_TITLE_HINTS = (
    "password", "passcode", "sign in", "log in", "login", "2fa",
    "authenticator", "one-time", "otp", "bank", "wallet", "seed phrase",
)

# Registrable domains where the FULL URL must never be captured, even when full-URL
# capture is enabled for the role. The domain (and category) may still be recorded, but
# the path/query — which can carry account numbers, claim IDs, health details — is dropped
# on-device before buffering. Admins should keep this airtight when turning full-URL on.
SENSITIVE_DOMAINS = {
    # banking / payments
    "chase.com", "bankofamerica.com", "wellsfargo.com", "paypal.com", "venmo.com",
    "americanexpress.com", "capitalone.com",
    # health / pharmacy
    "myhealth.com", "mychart.com", "cvs.com", "walgreens.com", "anthem.com", "kaiserpermanente.org",
    # password / identity
    "lastpass.com", "1password.com", "bitwarden.com",
}


def is_sensitive_app(process: str) -> bool:
    return (process or "").lower().removesuffix(".exe") in SENSITIVE_APPS


def looks_sensitive_title(title: str | None) -> bool:
    t = (title or "").lower()
    return any(h in t for h in SENSITIVE_TITLE_HINTS)


def is_sensitive_domain(domain: str | None) -> bool:
    reg = C.registrable_domain(domain or "")
    return bool(reg) and reg in SENSITIVE_DOMAINS


def redact_sample(sample, allow_full_url: bool = False):
    """Return a possibly-modified copy of the sample, or None to drop it entirely.

    When `allow_full_url` is False (default), the full URL is discarded and only the
    registrable domain is kept. When True, the full URL is preserved EXCEPT on sensitive
    domains (banking/health/identity), where the path is always dropped to domain-only.
    """
    if is_sensitive_app(sample.process):
        return None  # do not record sensitive apps at all
    title = sample.window_title
    if looks_sensitive_title(title):
        title = "[redacted]"

    # `domain` may arrive carrying a full URL (the heuristic capture). Resolve both the
    # registrable domain (always kept) and the full URL (kept only when allowed + safe).
    raw = sample.domain
    full = getattr(sample, "url", None) or raw  # url field preferred; else domain may hold it
    reg = C.registrable_domain(raw) if raw else None

    if allow_full_url and not is_sensitive_domain(raw):
        sample.url = full if (full and "/" in str(full)) else None
        sample.domain = reg
    else:
        # domain-only: drop the full URL entirely (sensitive domain or full-URL disabled)
        sample.url = None
        sample.domain = reg

    sample.window_title = title
    return sample


# --------------------------------------------------------------------------- #
# Screenshot frame redaction (§2 / plan Task 4) — the SECOND safety layer.
#
# The category allow-list (screenshot_policy) has already gated *whether* a frame is
# captured. This pass runs on-device, AFTER that gate, purely as defense-in-depth: it
# re-checks the same sensitive-app / -domain / -title signals used for text samples and
# fails CLOSED (drops the frame) on anything sensitive, unknown, or uncertain — so a
# policy gap can never leak readable pixels. Pure + stdlib only.
# --------------------------------------------------------------------------- #

def blur_frame(frame: Frame) -> Frame:
    """Heavily obscure a frame so on-screen text is unreadable (pure, stdlib).

    Pixelates by averaging NxN blocks. The block size scales with the larger edge
    (``max(width, height) // 32``) so the mosaic stays proportionally coarse at any
    resolution, and is clamped to a minimum of 16px so even tiny frames (e.g. test
    thumbnails) lose glyph-level detail — on-screen text is typically 8-16px tall, so a
    >=16px block spans and destroys whole glyphs. Every pixel in a block is replaced by
    that block's average color, collapsing intra-block variance toward zero — text
    becomes an unreadable smear. Returns a new Frame with identical dims and pixel-length.
    """
    w, h = frame.width, frame.height
    src = frame.pixels
    if w <= 0 or h <= 0:
        return Frame(width=w, height=h, pixels=bytes(src))

    block = max(16, max(w, h) // 32)
    out = bytearray(len(src))
    stride = w * 3

    for by in range(0, h, block):
        y1 = min(by + block, h)
        for bx in range(0, w, block):
            x1 = min(bx + block, w)
            n = (y1 - by) * (x1 - bx)
            # Accumulate the block's per-channel sum.
            sr = sg = sb = 0
            for y in range(by, y1):
                row = y * stride
                for x in range(bx, x1):
                    p = row + x * 3
                    sr += src[p]
                    sg += src[p + 1]
                    sb += src[p + 2]
            ar = sr // n
            ag = sg // n
            ab = sb // n
            # Paint the averaged color across the whole block.
            for y in range(by, y1):
                row = y * stride
                for x in range(bx, x1):
                    p = row + x * 3
                    out[p] = ar
                    out[p + 1] = ag
                    out[p + 2] = ab

    return Frame(width=w, height=h, pixels=bytes(out))


def redact_frame(frame: Frame, policy: str, *, process: str | None = None,
                 domain: str | None = None, title: str | None = None) -> Optional[Frame]:
    """Return the frame to store, or ``None`` to DROP it. Fails closed.

    Order of checks (any hit drops the frame):
      - ``policy == 'never'``            -> None
      - sensitive app in foreground      -> None
      - sensitive domain in foreground   -> None
      - credential-looking window title  -> None
    Then, on a clean frame:
      - ``policy == 'blur'``             -> blur_frame(frame)
      - ``policy == 'eligible'``         -> frame (unchanged, identity)
      - anything else / unknown policy   -> None (fail closed)

    Reuses ``is_sensitive_app`` / ``is_sensitive_domain`` / ``looks_sensitive_title`` so
    the frame layer honors exactly the same sensitivity rules as text redaction.
    """
    if policy == "never":
        return None
    if is_sensitive_app(process or ""):
        return None
    if is_sensitive_domain(domain):
        return None
    if looks_sensitive_title(title):
        return None

    if policy == "blur":
        return blur_frame(frame)
    if policy == "eligible":
        return frame
    return None  # unknown policy -> fail closed
