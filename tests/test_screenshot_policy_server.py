"""Per-category capture policy + server-side capture-rule resolver (smart screenshots, Task 1).

Covers:
  - the `capture_policy` column on `category` (default 'never', fail-closed by construction),
  - `taxonomy.capture_rules(conn)`: a flat list joining each taxonomy_rule to its category's
    capture_policy (match_type/pattern/policy per entry),
  - `taxonomy.resolve_capture_policy(app, domain, url, rules)`: matched policy, or 'never' for
    an unmatched foreground (fail closed). Reuses match_rule semantics.
"""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from server import db, taxonomy  # noqa: E402
from shared import contracts as C  # noqa: E402


class TestCapturePolicyColumn(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.conn = db.connect(self.path)
        db.init_db(self.conn)

    def tearDown(self):
        self.conn.close()
        os.unlink(self.path)

    def test_column_exists_with_never_default(self):
        cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(category)").fetchall()}
        self.assertIn("capture_policy", cols)
        # insert a category WITHOUT specifying capture_policy -> defaults to 'never'
        self.conn.execute(
            "INSERT INTO category(sub_category, coarse_class) VALUES ('some_tool','neutral')")
        self.conn.commit()
        row = self.conn.execute(
            "SELECT capture_policy FROM category WHERE sub_category='some_tool'").fetchone()
        self.assertEqual(row["capture_policy"], "never")


class TestCaptureRulesResolver(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.conn = db.connect(self.path)
        db.init_db(self.conn)
        # Seed: youtube.com -> social (eligible); app.ezlynx.com/* -> carrier_portal (never).
        # upsert so the policy lands whether or not the category was already seeded by init_db.
        self.conn.execute(
            "INSERT INTO category(sub_category, coarse_class, capture_policy) VALUES "
            "('social','distracting','eligible'),"
            "('carrier_portal','productive','never') "
            "ON CONFLICT(sub_category) DO UPDATE SET capture_policy=excluded.capture_policy")
        # OR REPLACE: the default seed already ships a youtube.com rule (->streaming); we
        # re-point it at 'social' for this test without tripping the UNIQUE(match_type,pattern).
        self.conn.execute(
            "INSERT OR REPLACE INTO taxonomy_rule(match_type, pattern, sub_category, priority) VALUES "
            "('domain','youtube.com','social',80),"
            "('url_path','app.ezlynx.com/*','carrier_portal',20)")
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        os.unlink(self.path)

    def test_capture_rules_join_policy(self):
        rules = taxonomy.capture_rules(self.conn)
        by_pat = {r["pattern"]: r for r in rules}
        self.assertIn("youtube.com", by_pat)
        self.assertIn("app.ezlynx.com/*", by_pat)
        # each entry carries match_type / pattern / policy
        yt = by_pat["youtube.com"]
        self.assertEqual(yt["match_type"], "domain")
        self.assertEqual(yt["policy"], "eligible")
        ez = by_pat["app.ezlynx.com/*"]
        self.assertEqual(ez["match_type"], "url_path")
        self.assertEqual(ez["policy"], "never")

    def test_resolve_matched_policies(self):
        rules = taxonomy.capture_rules(self.conn)
        self.assertEqual(
            taxonomy.resolve_capture_policy("chrome", "youtube.com",
                                            "https://youtube.com/watch?v=1", rules),
            "eligible")
        self.assertEqual(
            taxonomy.resolve_capture_policy("chrome", "app.ezlynx.com",
                                            "https://app.ezlynx.com/quotes/5", rules),
            "never")

    def test_resolve_unmatched_fails_closed(self):
        rules = taxonomy.capture_rules(self.conn)
        # a foreground nothing matches must resolve to 'never', never eligible
        self.assertEqual(
            taxonomy.resolve_capture_policy("someapp", "nowhere.example", None, rules),
            "never")

    def test_default_policy_is_never_when_category_missing(self):
        # a rule whose category row is absent must still fail closed (join yields no policy)
        self.conn.execute(
            "INSERT INTO taxonomy_rule(match_type, pattern, sub_category, priority) VALUES "
            "('domain','orphan.example','ghost_category',80)")
        self.conn.commit()
        rules = taxonomy.capture_rules(self.conn)
        by_pat = {r["pattern"]: r for r in rules}
        self.assertIn("orphan.example", by_pat)
        self.assertEqual(by_pat["orphan.example"]["policy"], "never")


class TestCapturePolicyContracts(unittest.TestCase):
    def test_enum_values(self):
        self.assertEqual(C.CapturePolicy.NEVER.value, "never")
        self.assertEqual(C.CapturePolicy.ELIGIBLE.value, "eligible")
        self.assertEqual(C.CapturePolicy.BLUR.value, "blur")

    def test_config_defaults_added(self):
        cd = C.CONFIG_DEFAULTS
        self.assertEqual(cd["screenshots.mode"], "off")
        self.assertEqual(cd["screenshots.cooldown_s"], 300)
        self.assertEqual(cd["screenshots.max_per_hour"], 6)
        self.assertEqual(cd["screenshots.distraction_trigger_s"], 90)
        self.assertEqual(cd["screenshots.backstop_interval_s"], 1200)
        self.assertEqual(cd["screenshots.downscale_px"], 1280)
        self.assertEqual(cd["screenshots.capture_meetings"], False)
        self.assertEqual(cd["screenshots.blur_default"], True)
        # existing keys preserved
        self.assertEqual(cd["screenshots.enabled"], False)
        self.assertEqual(cd["screenshots.interval_s"], 600)


if __name__ == "__main__":
    unittest.main()
