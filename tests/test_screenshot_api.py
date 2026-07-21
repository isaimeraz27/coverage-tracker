"""Audited, RBAC-scoped screenshot read endpoints (spec §4/§5; plan Task 6).

Seeds one machine + two users under DIFFERENT manager scopes, plus a `screenshot`
row for user A with a real blob file on disk. Asserts:
  - in-scope manager: list returns the row (with `reason`); blob GET returns 200 +
    the exact bytes + Content-Type image/png; and exactly ONE new audit_log row
    with action `view_screenshot` for that uid.
  - out-of-scope manager: list -> 403 AND blob -> 403, with NO audit_log row (no leak).
  - unknown image_id -> 404.
  - unauthenticated (no cookie) -> 401.

Metadata-only list writes NO audit row (matches how metadata reads work); the blob
reveal is the single audited event. Reads work regardless of SCREENSHOTS_ENABLED —
you must be able to review history even when capture is toggled off.
"""
import os
import sys
import json
import threading
import tempfile
import unittest
import urllib.request
import urllib.error
import http.cookiejar

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from server import api, db, auth  # noqa: E402

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"screenshot-A-pixels" * 4  # small stand-in blob
DAY = "2026-07-06"


class TestScreenshotApi(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        conn = db.connect(self.path)
        db.init_db(conn)

        # one machine, two users (A watched by the scoped manager, B not)
        mfk = db.resolve_machine(conn, "ws-shot", auto_provision=True, hostname="WS-SHOT")
        self.uid_a = db.resolve_user(conn, mfk, "alice", auto_provision=True)
        self.uid_b = db.resolve_user(conn, mfk, "bob", auto_provision=True)

        # admin (sees all) + a scoped manager who can see ONLY user A
        auth.create_first_admin(conn, "root", "pw")
        self.mgr_in = auth.create_manager(conn, "mgr_in", "pw", role="manager")
        auth.set_manager_scope(conn, self.mgr_in, [self.uid_a])
        self.mgr_out = auth.create_manager(conn, "mgr_out", "pw", role="manager")
        auth.set_manager_scope(conn, self.mgr_out, [self.uid_b])

        # a screenshot row for user A, blob written to a real file at stored_path
        self.image_id = "img-alice-001"
        self.blob_path = os.path.join(tempfile.gettempdir(), "shot_" + self.image_id + ".bin")
        with open(self.blob_path, "wb") as fh:
            fh.write(PNG_BYTES)
        conn.execute(
            "INSERT INTO screenshot(machine_fk,user_fk,image_id,taken_ts,monitor,width,height,"
            "phash,redacted,stored_path,encrypted,reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (mfk, self.uid_a, self.image_id, DAY + "T10:00:00", 0, 200, 120,
             "abc123", 1, self.blob_path, 0, "distraction"))
        conn.commit()
        conn.close()

        self.srv = api.make_server(0, self.path)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.port}"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        os.unlink(self.path)
        if os.path.exists(self.blob_path):
            os.unlink(self.blob_path)

    # -- helpers ----------------------------------------------------------- #
    def _opener(self):
        return urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def _login(self, opener, username, password="pw"):
        data = json.dumps({"username": username, "password": password}).encode()
        req = urllib.request.Request(self.url + "/api/v1/login", data=data,
                                     headers={"Content-Type": "application/json"}, method="POST")
        with opener.open(req) as r:
            self.assertEqual(r.status, 200)

    def _get(self, opener, path, raw=False):
        req = urllib.request.Request(self.url + path, method="GET")
        try:
            with opener.open(req) as r:
                body = r.read()
                ct = r.headers.get("Content-Type", "")
                return r.status, (body if raw else json.loads(body or b"{}")), ct
        except urllib.error.HTTPError as e:
            return e.code, (e.read() if raw else json.loads(e.read() or b"{}")), \
                e.headers.get("Content-Type", "")

    def _audit_rows(self, action="view_screenshot"):
        with self.srv.lock:
            return self.srv.conn.execute(
                "SELECT manager_fk, target_user_fk, detail FROM audit_log WHERE action=?",
                (action,)).fetchall()

    # -- tests ------------------------------------------------------------- #
    def test_in_scope_manager_lists_and_reveals_with_one_audit_row(self):
        op = self._opener()
        self._login(op, "mgr_in")

        # list returns the row with its reason (metadata only, no audit)
        st, body, _ = self._get(op, f"/api/v1/screenshots?uid={self.uid_a}&day={DAY}")
        self.assertEqual(st, 200)
        shots = body["screenshots"]
        self.assertEqual(len(shots), 1)
        self.assertEqual(shots[0]["image_id"], self.image_id)
        self.assertEqual(shots[0]["reason"], "distraction")
        self.assertEqual(shots[0]["redacted"], 1)
        self.assertEqual(self._audit_rows(), [])  # listing metadata does NOT audit

        # blob reveal streams the exact bytes as image/png
        st, raw, ct = self._get(op, f"/api/v1/screenshots/{self.image_id}", raw=True)
        self.assertEqual(st, 200)
        self.assertEqual(raw, PNG_BYTES)
        self.assertEqual(ct, "image/png")

        # exactly ONE audit row, action view_screenshot, for user A
        rows = self._audit_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["manager_fk"], self.mgr_in)
        self.assertEqual(rows[0]["target_user_fk"], self.uid_a)

    def test_out_of_scope_manager_blocked_no_audit(self):
        op = self._opener()
        self._login(op, "mgr_out")

        st, _, _ = self._get(op, f"/api/v1/screenshots?uid={self.uid_a}&day={DAY}")
        self.assertEqual(st, 403)

        st, _, _ = self._get(op, f"/api/v1/screenshots/{self.image_id}", raw=True)
        self.assertEqual(st, 403)

        # no leak: the blocked reveal wrote no audit row
        self.assertEqual(self._audit_rows(), [])

    def test_unknown_image_id_404(self):
        op = self._opener()
        self._login(op, "root")  # admin sees all, so this is a true 404 not a masked 403
        st, _, _ = self._get(op, "/api/v1/screenshots/does-not-exist", raw=True)
        self.assertEqual(st, 404)

    def test_unauthenticated_401(self):
        anon = urllib.request.build_opener()  # no cookie jar
        st, _, _ = self._get(anon, f"/api/v1/screenshots?uid={self.uid_a}&day={DAY}")
        self.assertEqual(st, 401)
        st, _, _ = self._get(anon, f"/api/v1/screenshots/{self.image_id}", raw=True)
        self.assertEqual(st, 401)


if __name__ == "__main__":
    unittest.main()
