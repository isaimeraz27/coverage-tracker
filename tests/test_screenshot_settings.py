"""Screenshot controllability (plan Task 8a; spec §6).

Live-server tests proving the *server half* of the settings + per-category-policy surface:
  - PUT /api/v1/settings persists the screenshot keys; GET reflects them; and
    db.screenshot_config coerces the string setting values back to bool/int.
  - The ingest enable gate is DYNAMIC: with screenshots.enabled "0" a SCREENSHOT event is
    dropped (no row); after PUT-enabling it, the same ingest INSERTS a row — no restart.
  - POST /api/v1/admin/category-capture-policy sets a category's capture_policy; it shows in
    the categories GET and changes what taxonomy.capture_rules emits for a rule on that
    category; an invalid policy -> 400.
  - POST /api/v1/admin/purge-now returns a counts dict and is admin-gated (non-admin -> 403).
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
from server import api, db, auth, taxonomy  # noqa: E402
from shared import contracts as C  # noqa: E402

DAY = "2026-07-06"


class TestScreenshotSettings(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        conn = db.connect(self.path)
        db.init_db(conn)

        # one machine + user; an admin (sees all) and a plain manager (non-admin)
        self.mfk = db.resolve_machine(conn, "ws-cfg", auto_provision=True, hostname="WS-CFG")
        self.uid = db.resolve_user(conn, self.mfk, "alice", auto_provision=True)
        auth.create_first_admin(conn, "root", "pw")
        self.mgr = auth.create_manager(conn, "plain", "pw", role="manager")

        # a taxonomy rule whose category we can flip the policy on: youtube.com -> streaming
        db.set_setting(conn, "screenshots.enabled", "0")
        conn.execute(
            "INSERT OR IGNORE INTO taxonomy_rule"
            "(match_type,pattern,sub_category,is_meeting,priority,enabled,notes,created_ts,updated_ts) "
            "VALUES ('domain','youtube.com','streaming',0,80,1,NULL,?,?)",
            (db.now_iso(), db.now_iso()))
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

    def _req(self, opener, method, path, obj=None):
        data = json.dumps(obj).encode() if obj is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        req = urllib.request.Request(self.url + path, data=data, headers=headers, method=method)
        try:
            with opener.open(req) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def _dbconn(self):
        return self.srv.conn

    # -- 1. settings persist + coerce -------------------------------------- #
    def test_settings_put_persists_and_coerces(self):
        op = self._opener()
        self._login(op, "root")
        st, body = self._req(op, "PUT", "/api/v1/settings",
                             {"screenshots.enabled": "1", "screenshots.cooldown_s": "123"})
        self.assertEqual(st, 200)
        # GET returns the persisted STRINGS
        st, got = self._req(op, "GET", "/api/v1/settings")
        self.assertEqual(st, 200)
        self.assertEqual(got["screenshots.enabled"], "1")
        self.assertEqual(got["screenshots.cooldown_s"], "123")
        # db.screenshot_config COERCES them back to bool/int
        with self.srv.lock:
            cfg = db.screenshot_config(self.srv.conn)
        self.assertIs(cfg["enabled"], True)
        self.assertEqual(cfg["cooldown_s"], 123)
        self.assertIsInstance(cfg["cooldown_s"], int)

    # -- 2. DYNAMIC enable gate (no restart) ------------------------------- #
    def _ingest_screenshot(self, image_id):
        """Ship a single SCREENSHOT metadata event with a valid agent token; return the
        ingest response dict. The token is minted + stored (sha256) the same way enroll does."""
        tok = C.make_agent_token("ws-cfg")
        with self.srv.lock:
            self.srv.conn.execute("UPDATE machine SET token=?, revoked=0 WHERE id=?",
                                  (auth.hash_token(tok), self.mfk))
            self.srv.conn.commit()
        ev = {"kind": C.EventKind.SCREENSHOT.value, "client_event_id": image_id,
              "ts": DAY + "T10:00:00", "image_id": image_id, "monitor": 0,
              "width": 100, "height": 60, "phash": "abc", "redacted": True,
              "reason": "distraction"}
        payload = {"agent_token": tok, "username": "alice", "events": [ev]}
        data = json.dumps(payload).encode()
        req = urllib.request.Request(self.url + "/api/v1/ingest", data=data,
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.build_opener().open(req) as r:
            return json.loads(r.read() or b"{}")

    def _shot_count(self, image_id):
        with self.srv.lock:
            return self.srv.conn.execute(
                "SELECT COUNT(*) c FROM screenshot WHERE image_id=?", (image_id,)).fetchone()["c"]

    def test_dynamic_enable_gate_drops_then_inserts(self):
        # disabled (seeded "0"): a SCREENSHOT ingest is dropped, no row
        res = self._ingest_screenshot("shot-disabled")
        self.assertEqual(res.get("accepted", 0), 0)
        self.assertEqual(self._shot_count("shot-disabled"), 0)

        # flip the setting on via the API (no server restart)
        op = self._opener()
        self._login(op, "root")
        st, _ = self._req(op, "PUT", "/api/v1/settings", {"screenshots.enabled": "1"})
        self.assertEqual(st, 200)

        # The effective gate is (screenshots.enabled AND host-encryption attested). This test
        # exercises the SETTING half, so attest the host for the insert; try/finally so the env
        # never leaks to other tests (_host_screenshots_ok reads os.environ at call time).
        prev = os.environ.get("TRACKER_SCREENSHOTS_HOST_ENCRYPTED")
        os.environ["TRACKER_SCREENSHOTS_HOST_ENCRYPTED"] = "1"
        try:
            # now the same ingest INSERTS a row — proves the gate reads settings live
            res = self._ingest_screenshot("shot-enabled")
            self.assertEqual(res.get("accepted", 0), 1)
            self.assertEqual(self._shot_count("shot-enabled"), 1)
        finally:
            if prev is None:
                os.environ.pop("TRACKER_SCREENSHOTS_HOST_ENCRYPTED", None)
            else:
                os.environ["TRACKER_SCREENSHOTS_HOST_ENCRYPTED"] = prev

    # -- 3. per-category capture policy ------------------------------------ #
    def test_category_capture_policy_sets_and_flows_to_capture_rules(self):
        op = self._opener()
        self._login(op, "root")

        # baseline: streaming defaults to 'never' -> capture_rules emits never for youtube
        with self.srv.lock:
            rules0 = taxonomy.capture_rules(self.srv.conn)
        yt0 = next(r for r in rules0 if r["pattern"] == "youtube.com")
        self.assertEqual(yt0["policy"], "never")

        # set streaming -> eligible
        st, body = self._req(op, "POST", "/api/v1/admin/category-capture-policy",
                             {"sub_category": "streaming", "policy": "eligible"})
        self.assertEqual(st, 200)

        # categories GET now carries capture_policy
        st, cats = self._req(op, "GET", "/api/v1/admin/categories")
        self.assertEqual(st, 200)
        streaming = next(c for c in cats["categories"] if c["sub_category"] == "streaming")
        self.assertEqual(streaming["capture_policy"], "eligible")

        # and capture_rules now emits eligible for the youtube rule
        with self.srv.lock:
            rules1 = taxonomy.capture_rules(self.srv.conn)
        yt1 = next(r for r in rules1 if r["pattern"] == "youtube.com")
        self.assertEqual(yt1["policy"], "eligible")

        # a write audit row was recorded
        with self.srv.lock:
            n = self.srv.conn.execute(
                "SELECT COUNT(*) c FROM audit_log WHERE action='config.capture_policy'"
            ).fetchone()["c"]
        self.assertGreaterEqual(n, 1)

    def test_category_capture_policy_invalid_400(self):
        op = self._opener()
        self._login(op, "root")
        st, body = self._req(op, "POST", "/api/v1/admin/category-capture-policy",
                             {"sub_category": "streaming", "policy": "sometimes"})
        self.assertEqual(st, 400)

    def test_category_capture_policy_requires_admin(self):
        op = self._opener()
        self._login(op, "plain")  # non-admin manager
        st, _ = self._req(op, "POST", "/api/v1/admin/category-capture-policy",
                          {"sub_category": "streaming", "policy": "eligible"})
        self.assertEqual(st, 403)

    # -- 4. purge-now ------------------------------------------------------ #
    def test_purge_now_returns_counts_and_is_admin_gated(self):
        # admin: returns a dict of purge counts
        op = self._opener()
        self._login(op, "root")
        st, body = self._req(op, "POST", "/api/v1/admin/purge-now")
        self.assertEqual(st, 200)
        self.assertIn("purged", body)
        self.assertIsInstance(body["purged"], dict)
        # the standard retention buckets appear in the counts
        self.assertIn("screenshot", body["purged"])

        # non-admin: 403
        op2 = self._opener()
        self._login(op2, "plain")
        st, _ = self._req(op2, "POST", "/api/v1/admin/purge-now")
        self.assertEqual(st, 403)


if __name__ == "__main__":
    unittest.main()
