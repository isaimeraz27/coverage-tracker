"""Read the active browser tab's URL on Windows via UI Automation.

This is the one piece that needs COM. We use `comtypes` (a small, pure-Python, dependency-
free COM wrapper) rather than ~300 lines of hand-rolled ctypes vtables, because the latter
is brittle across Windows/browser versions and untestable off-Windows.

It is **optional and fail-safe**: comtypes is imported lazily inside the reader; if it is
not installed, or any COM/UI-Automation call fails, `read()` returns None and the agent
falls back to title-based domain parsing. A URL-read failure must never affect the rest of
capture.

Chromium-family browsers expose their accessibility tree (and thus the omnibox) on demand;
if the URL never resolves, launching the browser with `--force-renderer-accessibility`
forces it on. See docs/WINDOWS_TEST.md.
"""
from __future__ import annotations

import logging
import threading
from typing import Optional, Callable

log = logging.getLogger("agent.browser_url")

# Hard ceiling for a single URL read. UIA is a synchronous cross-process COM call into the
# foreground browser's accessibility provider; a wedged tab can block forever. We run it on a
# throwaway worker thread and abandon it if it overruns — the agent loop must never freeze on
# a browser (Root Cause C). A healthy omnibox read is a few ms; 0.4s is generous headroom.
URL_READ_TIMEOUT_S = 0.4


def read_with_timeout(fn: "Callable[[], Optional[str]]", timeout_s: float = URL_READ_TIMEOUT_S):
    """Run `fn` on a daemon worker thread; return its result, or None if it raises or exceeds
    `timeout_s`. On timeout the worker is abandoned (a hung COM call can't be force-killed in
    Python) but the caller returns immediately — the daemon dies with the process."""
    box: dict = {}

    def _run():
        try:
            box["v"] = fn()
        except BaseException as e:            # COM errors, anything — never propagate
            box["e"] = e

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    t.join(timeout_s)
    if t.is_alive() or "e" in box:
        return None                           # timed out or raised — abandon
    return box.get("v")

# UI Automation control type id for Edit (the omnibox is an Edit control)
_UIA_EDIT = 50004
# property id for ControlType
_UIA_CONTROLTYPE_PROPERTY = 30003
# ValueValue property id — reading this directly is far more robust than fetching the
# ValuePattern and casting it (verified on real Windows: the omnibox Edit exposes the
# full URL on this property).
_UIA_VALUEVALUE_PROPERTY = 30045
# TreeScope_Descendants
_TREESCOPE_DESCENDANTS = 4

# Name hints for the address bar across browsers (Edge/Chrome = "Address and search bar";
# Firefox = "Search with ... or enter address"). We also fall back to the first Edit whose
# value looks like a URL.
_OMNIBOX_HINTS = ("address and search bar", "address field", "search or enter address",
                  "enter address", "url")


class UrlReader:
    """Holds the IUIAutomation instance (COM init is expensive — create it once)."""

    def __init__(self):
        self._uia = None
        self._ok = True   # flips False permanently if COM is unavailable, so we stop trying
        self._skip_until = 0.0   # after a read timeout, skip reads briefly (avoid thread pileup)
        self._init_uia()

    def _init_uia(self):
        try:
            # Redirect comtypes' generated-module dir to a WRITABLE location BEFORE any
            # GetModule. In a PyInstaller onefile exe the bundled comtypes/gen/ lives in the
            # read-only _MEIPASS temp dir, so GetModule's runtime codegen would fail; point it
            # at %LOCALAPPDATA%\CoverageAgent\gen (matches the installer's dir convention).
            import os as _os, tempfile as _tmp, comtypes.client as _cc
            _gen = _os.path.join(_os.environ.get("LOCALAPPDATA", _tmp.gettempdir()),
                                 "CoverageAgent", "gen")
            _os.makedirs(_gen, exist_ok=True)
            _cc.gen_dir = _gen
            # Lazy + Windows-only. The CORRECT comtypes pattern: generate the typed module
            # from the type library first, THEN create the coclass — otherwise CreateObject
            # returns an untyped IUnknown and ElementFromHandle/etc. don't exist on it.
            from comtypes.client import CreateObject, GetModule
            GetModule("UIAutomationCore.dll")              # one-time codegen (cached)
            from comtypes.gen.UIAutomationClient import CUIAutomation
            self._uia = CreateObject(CUIAutomation)
        except Exception as e:
            self._ok = False
            log.info("UI Automation unavailable (urls will fall back to title): %s", e)

    @property
    def available(self) -> bool:
        return self._ok and self._uia is not None

    def read(self, hwnd) -> Optional[str]:
        """Return the active tab's URL for a browser window, or None on any failure.
        The COM work runs under a hard timeout so a wedged tab can never freeze the agent
        (Root Cause C). After a timeout we cool down for a few seconds so we don't spawn a
        fresh worker thread every poll while the tab stays stuck."""
        import time as _t
        if not self.available or not hwnd:
            return None
        if _t.monotonic() < self._skip_until:
            return None                          # cooling down from a recent timeout

        def _work():
            element = self._uia.ElementFromHandle(hwnd)
            if not element:
                return None
            return self._normalize(self._find_omnibox_value(element))

        t0 = _t.monotonic()
        result = read_with_timeout(_work)
        if result is None and (_t.monotonic() - t0) >= URL_READ_TIMEOUT_S:
            self._skip_until = _t.monotonic() + 5.0   # timed out → back off 5s
            log.debug("url read timed out; backing off")
        return result

    def _find_omnibox_value(self, root) -> Optional[str]:
        """Find the address-bar Edit control and read its value (the URL)."""
        try:
            cond = self._uia.CreatePropertyCondition(_UIA_CONTROLTYPE_PROPERTY, _UIA_EDIT)
            edits = root.FindAll(_TREESCOPE_DESCENDANTS, cond)
            n = edits.Length if edits else 0
            best = None
            for i in range(n):
                el = edits.GetElement(i)
                try:
                    name = (el.CurrentName or "").lower()
                except Exception:
                    name = ""
                val = self._value_of(el)
                if val and any(h in name for h in _OMNIBOX_HINTS):
                    return val                       # confident match by name hint
                if val and ("." in val or "/" in val) and best is None:
                    best = val                       # first URL-ish Edit as fallback
            return best
        except Exception as e:
            log.debug("omnibox search failed: %s", e)
            return None

    def _value_of(self, element) -> Optional[str]:
        # Read the ValueValue property directly — robust and avoids fragile pattern casting.
        try:
            v = element.GetCurrentPropertyValue(_UIA_VALUEVALUE_PROPERTY)
            return v or None
        except Exception:
            return None

    @staticmethod
    def _normalize(url: Optional[str]) -> Optional[str]:
        if not url:
            return None
        u = url.strip()
        if not u or " " in u and "://" not in u:
            return None
        if "://" not in u:
            u = "https://" + u   # omnibox often omits the scheme
        return u


def read_active_url(hwnd) -> Optional[str]:
    """One-shot convenience (creates a reader each call — prefer UrlReader for the loop)."""
    return UrlReader().read(hwnd)
