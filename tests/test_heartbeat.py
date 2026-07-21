"""Root Cause C (liveness half): the agent writes a heartbeat file each loop iteration and
the watchdog restarts a HUNG-but-alive agent when that file goes stale."""
import os
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from agent import agent  # noqa: E402
from agent.paths import data_path  # noqa: E402


class TestTouchHeartbeat(unittest.TestCase):
    def test_touch_writes_recent_mtime(self):
        hb = data_path(agent.HEARTBEAT_FILE)
        if os.path.exists(hb):
            os.remove(hb)
        agent.touch_heartbeat()
        self.assertTrue(os.path.exists(hb))
        self.assertLess(abs(time.time() - os.path.getmtime(hb)), 5)
        os.remove(hb)

    def test_touch_never_raises(self):
        # even if the path is unwritable, it must swallow (a heartbeat failure can't kill the loop)
        agent.touch_heartbeat()   # smoke: no exception


class TestWatchdogScriptChecksLiveness(unittest.TestCase):
    """The generated watchdog.ps1 (in the install script) must check heartbeat staleness,
    not just process presence — otherwise a frozen agent is never restarted."""
    def _script(self):
        import threading, tempfile, urllib.request
        from server import api, db
        fd, path = tempfile.mkstemp(suffix=".db"); os.close(fd)
        pre = db.connect(path); db.init_db(pre); pre.close()
        srv = api.make_server(0, path)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/install.ps1?code=abc123") as r:
                return r.read()
        finally:
            srv.shutdown(); srv.server_close(); os.unlink(path)

    def test_watchdog_uses_heartbeat_staleness(self):
        s = self._script()
        self.assertIn(b"agent_heartbeat", s)              # reads the heartbeat file
        self.assertIn(b"LastWriteTime", s)                # checks its age
        self.assertIn(b"Stop-Process", s)                 # kills a hung instance
        self.assertIn(b"Get-Process", s)                  # still handles the not-running case


if __name__ == "__main__":
    unittest.main()
