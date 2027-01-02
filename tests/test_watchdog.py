"""Regression checks with synthetic processes; do not terminate SOLIDWORKS."""

import contextlib
import io
import subprocess
import sys
import unittest
from unittest.mock import patch

from swkit import watchdog as sw_watchdog


class WatchdogTests(unittest.TestCase):
    def target(self, seconds):
        proc = subprocess.Popen([sys.executable, "-c", f"import time; time.sleep({seconds})"])
        self.addCleanup(self.stop, proc)
        return proc

    @staticmethod
    def stop(proc):
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=5)

    def supervise(self, target, worker_seconds, **kwargs):
        log = io.StringIO()
        with contextlib.redirect_stderr(log):
            result = sw_watchdog.supervise(
                target.pid,
                [sys.executable, "-c", f"import time; time.sleep({worker_seconds})"],
                poll_interval=0.05,
                **kwargs,
            )
        return result, log.getvalue()

    def test_target_exit_interrupts_blocked_worker(self):
        target = self.target(0.5)
        result, log = self.supervise(target, 30, timeout=5)
        self.assertEqual(result, 70)
        self.assertIn('"event": "target_exited"', log)

    def test_timeout_keeps_target_alive(self):
        target = self.target(30)
        result, log = self.supervise(target, 30, timeout=0.3, report_interval=0.1)
        self.assertEqual(result, 71)
        self.assertIn('"event": "worker_timeout"', log)
        self.assertIn('"event": "worker_still_running"', log)
        self.assertIsNone(target.poll())

    def test_hung_window_then_recovery_is_reported(self):
        target = self.target(30)
        with patch.object(sw_watchdog, "window_status", side_effect=[False] * 5 + [True] * 30):
            result, log = self.supervise(target, 0.8, timeout=5, hang_warning=0.1)
        self.assertEqual(result, 0)
        self.assertIn('"event": "window_unresponsive"', log)
        self.assertIn('"event": "window_recovered"', log)
        self.assertIsNone(target.poll())


if __name__ == "__main__":
    unittest.main()
