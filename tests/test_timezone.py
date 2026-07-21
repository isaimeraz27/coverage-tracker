"""Root Cause A: activity is stamped in UTC but must be bucketed by the EMPLOYEE'S local
timezone for both the day-key and the hourly timeline. Before this fix, a non-UTC employee's
day was split across two UTC calendar days and the timeline drew UTC hours ('only 1-2 PM')."""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from server import db, rollup  # noqa: E402
from shared import contracts as C  # noqa: E402


def _seed_user(conn, tz="America/Bogota"):
    conn.execute("INSERT INTO machine(machine_id, hostname) VALUES('m1','m1')")
    conn.execute("INSERT INTO role(name) VALUES('r')")
    rid = conn.execute("SELECT id FROM role WHERE name='r'").fetchone()["id"]
    conn.execute("INSERT INTO app_user(machine_fk, username, display_name, role_fk, tz) "
                 "VALUES(1,'u','U',?,?)", (rid, tz))
    return conn.execute("SELECT id FROM app_user WHERE username='u'").fetchone()["id"]


def _ev(conn, uid, ts_utc, app, sub, active_ms, idle_ms=0, state="active"):
    conn.execute(
        "INSERT INTO activity_event(user_fk,machine_fk,client_event_id,ts,ts_norm,app,domain,"
        "url,sub_category,category_code,state,active_ms,idle_ms,is_meeting) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (uid, 1, ts_utc + app, ts_utc, ts_utc, app, None, None, sub,
         C.coarse_of(sub).value, state, active_ms, idle_ms, 0))


class TestHourlyTimezone(unittest.TestCase):
    def test_utc_default_unchanged(self):
        # No tz passed -> behaves exactly as before (buckets by UTC hour). Protects old tests.
        rows = [{"ts": "2026-07-21T14:00:00+00:00", "sub_category": "work_comms",
                 "state": "active", "active_ms": 600000, "idle_ms": 0, "is_meeting": 0}]
        out = rollup.hourly_buckets(rows, {"work_start": 8, "work_end": 18})
        by = {h["hour"]: h for h in out["hours"]}
        self.assertEqual(by[14]["productive_s"], 600)   # UTC hour 14

    def test_bogota_shifts_hour_back_5(self):
        # 14:00 UTC is 09:00 in Bogota (UTC-5). Timeline must show hour 9, not 14.
        rows = [{"ts": "2026-07-21T14:00:00+00:00", "sub_category": "work_comms",
                 "state": "active", "active_ms": 600000, "idle_ms": 0, "is_meeting": 0}]
        out = rollup.hourly_buckets(rows, {"work_start": 8, "work_end": 18}, tz="America/Bogota")
        by = {h["hour"]: h for h in out["hours"]}
        self.assertEqual(by[9]["productive_s"], 600)    # LOCAL hour 9
        self.assertEqual(by.get(14, {"productive_s": 0})["productive_s"], 0)


class TestDayKeyTimezone(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.conn = db.connect(self.path)
        db.init_db(self.conn)
        self.uid = _seed_user(self.conn, tz="America/Bogota")

    def tearDown(self):
        self.conn.close()
        os.unlink(self.path)

    def test_late_local_evening_stays_on_local_day(self):
        # 2026-07-21 22:00 Bogota == 2026-07-22 03:00 UTC. The employee's work happened on
        # the 21st (their local day); it must roll up under 2026-07-21, NOT 2026-07-22.
        _ev(self.conn, self.uid, "2026-07-22T03:00:00+00:00", "outlook", "work_comms", 600000)
        self.conn.commit()
        L21, _, _ = rollup.build_ledger(self.conn, self.uid, "2026-07-21")
        L22, _, _ = rollup.build_ledger(self.conn, self.uid, "2026-07-22")
        self.assertGreater(L21.on_task_active_s + L21.other_active_s, 0)  # counted on the 21st
        self.assertEqual(L22.on_task_active_s + L22.other_active_s, 0)    # NOT on the 22nd


class TestValidTz(unittest.TestCase):
    def test_valid_and_invalid(self):
        self.assertTrue(rollup.valid_tz("America/Bogota"))
        self.assertTrue(rollup.valid_tz("UTC"))
        self.assertTrue(rollup.valid_tz(""))          # empty == UTC
        self.assertTrue(rollup.valid_tz(None))
        self.assertFalse(rollup.valid_tz("Mars/Olympus"))
        self.assertFalse(rollup.valid_tz("America/Nowhere"))


if __name__ == "__main__":
    unittest.main()
