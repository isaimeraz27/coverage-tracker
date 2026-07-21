"""Host-encryption attestation gate for screenshot capture/store (feat/smart-screenshots).

Screenshots are stored plaintext; at-rest protection is host-level (an OS-encrypted
volume). So the server must REFUSE to capture/store screenshots unless the operator has
attested the host is encrypted via the deploy-time env flag TRACKER_SCREENSHOTS_HOST_ENCRYPTED.
The effective gate is: db.screenshots_enabled(conn) AND _host_screenshots_ok(). Flipping the
dashboard toggle alone is NOT enough — enabling capture in production requires a deliberate
deploy-time flag.

Asserts (screenshots.enabled=1 throughout — the host env is the variable under test):
  - env UNSET  -> a SCREENSHOT ingest event inserts NO row; the blob POST returns 403.
  - env "1"    -> ingest inserts a row; the blob POST succeeds (200).
  - GET /api/v1/settings carries screenshots.host_encrypted reflecting the env ("0"/"1").
  - GET /api/v1/disclosure `screenshots` is False when the host env is unset even though the
    setting is on (and True once attested).

The read endpoints (Task 6 list/blob GET) are intentionally NOT gated — reviewing history
must keep working regardless. os.environ is managed with try/finally so it never leaks.
"""
import os
import sys
import json
import contextlib
import threading
import tempfile
import unittest
import urllib.request
import urllib.error
import http.cookiejar

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from server import api, db, auth  # noqa: E402
from agent import shipper  # noqa: E402
from shared import contracts as C  # noqa: E402

HOST_ENV = "TRACKER_SCREENSHOTS_HOST_ENCRYPTED"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"hostgate-pixels" * 4  # small stand-in blob
DAY = "2026-07-06"


@contextlib.contextmanager
def host_encrypted(value):
    """Set (value="1") or force-unset (value=None) the host attestation env for the block,
    restoring the prior state on exit. try/finally so a raised assertion never leaks the env
    into other tests. _host_screenshots_ok() reads os.environ at CALL time, so this controls
    what the live server sees per request even though it runs on another thread."""
    prev = os.environ.get(HOST_ENV)
    try:
        if value is None:
            os.environ.pop(HOST_ENV, None)
        else:
            os.environ[HOST_ENV] = value
        yield
    finally:
        if prev is None:
            os.environ.pop(HOST_ENV, None)
        else:
            os.environ[HOST_ENV] = prev


class TestScreenshotHostGate(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        # unlink is registered FIRST so, under addCleanup's LIFO order, it runs LAST —
        # after shutdown + server_close (which closes the sqlite conn). Unlinking before the
        # conn closes locks the file on Windows (WinError 32); this is the discipline the repo
        # standardized on.
        self.addCleanup(os.unlink, self.path)

        pre = db.connect(self.path)
        db.init_db(pre)
        # The dashboard toggle is ON for every test here — the host attestation env is the only
        # variable. This proves the setting alone does not enable capture.
        db.set_setting(pre, "screenshots.enabled", "1")
        auth.create_first_admin(pre, "root", "pw")   # admin for the /settings read
        self.code = auth.issue_enrollment_code(pre, "ws-hostgate-01")
        pre.close()

        self.srv = api.make_server(0, self.path)
        self.addCleanup(self.srv.server_close)   # runs before unlink; closes the conn
        self.addCleanup(self.srv.shutdown)       # runs first; stops serve_forever
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.port}"

        self.token = shipper.enroll(self.url, self.code, "WS-HOSTGATE-01")
        self.assertTrue(self.token and self.token.startswith("eat_"))
        self.shipper = shipper.Shipper(self.url, self.token, "sam")

    # -- helpers ----------------------------------------------------------- #
    def _shot_event(self, image_id):
        return {
            "kind": C.EventKind.SCREENSHOT.value,
            "client_event_id": C.new_client_event_id(),
            "ts": DAY + "T10:00:00+00:00",
            "image_id": image_id,
            "monitor": 0, "width": 200, "height": 120,
            "phash": "hostgate-phash", "redacted": True, "reason": "distraction",
        }

    def _count_shots(self):
        with self.srv.lock:
            return self.srv.conn.execute("SELECT COUNT(*) FROM screenshot").fetchone()[0]

    def _stored_path(self, image_id):
        with self.srv.lock:
            row = self.srv.conn.execute(
                "SELECT stored_path FROM screenshot WHERE image_id=?", (image_id,)).fetchone()
        return row["stored_path"] if row else None

    def _post_blob(self, image_id, blob=PNG_BYTES):
        """POST the blob to the §3.7 store endpoint; return the HTTP status (200 or the error
        code) without raising, so the gate's 403 is observable as a value."""
        url = f"{self.url}/api/v1/screenshots?token={self.token}&image_id={image_id}"
        req = urllib.request.Request(url, data=blob,
                                     headers={"Content-Type": "application/octet-stream"})
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code

    def _admin_opener(self):
        op = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        data = json.dumps({"username": "root", "password": "pw"}).encode()
        req = urllib.request.Request(self.url + "/api/v1/login", data=data,
                                     headers={"Content-Type": "application/json"}, method="POST")
        with op.open(req) as r:
            self.assertEqual(r.status, 200)
        return op

    def _get_json(self, path, opener=None):
        req = urllib.request.Request(self.url + path, method="GET")
        opn = opener or urllib.request.build_opener()
        with opn.open(req) as r:
            return json.loads(r.read() or b"{}")

    # -- tests ------------------------------------------------------------- #
    def test_host_unset_blocks_ingest_and_blob(self):
        """Setting on, host NOT attested -> capture is refused: ingest drops the event (no row)
        and the blob store 403s."""
        with host_encrypted(None):
            resp = self.shipper.post([self._shot_event("img-blocked")])
            self.assertEqual(resp["accepted"], 0)      # screenshot event was dropped...
            self.assertEqual(self._count_shots(), 0)   # ...so NO row landed
            self.assertEqual(self._post_blob("img-blocked"), 403)

    def test_host_set_permits_ingest_and_blob(self):
        """Setting on AND host attested -> both gates pass: ingest inserts a row and the blob
        store returns 200."""
        with host_encrypted("1"):
            resp = self.shipper.post([self._shot_event("img-ok")])
            self.assertEqual(resp["accepted"], 1)
            self.assertEqual(self._count_shots(), 1)
            self.assertEqual(self._post_blob("img-ok"), 200)
        # tidy up the blob the store wrote to data/screenshots (best-effort, no litter)
        p = self._stored_path("img-ok")
        if p and os.path.isfile(p):
            self.addCleanup(os.unlink, p)

    def test_settings_surfaces_host_encrypted_flag(self):
        """GET /api/v1/settings injects screenshots.host_encrypted as a runtime fact reflecting
        the env: '0' when unset, '1' when attested."""
        op = self._admin_opener()
        with host_encrypted(None):
            body = self._get_json("/api/v1/settings", opener=op)
            self.assertEqual(body["screenshots.host_encrypted"], "0")
        with host_encrypted("1"):
            body = self._get_json("/api/v1/settings", opener=op)
            self.assertEqual(body["screenshots.host_encrypted"], "1")

    def test_disclosure_screenshots_tracks_host_env(self):
        """/api/v1/disclosure `screenshots` is the EFFECTIVE gate: False when the host env is
        unset even though screenshots.enabled=1, True once attested."""
        with host_encrypted(None):
            self.assertFalse(self._get_json("/api/v1/disclosure")["screenshots"])
        with host_encrypted("1"):
            self.assertTrue(self._get_json("/api/v1/disclosure")["screenshots"])


if __name__ == "__main__":
    unittest.main()
