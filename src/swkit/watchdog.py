"""Run a SOLIDWORKS automation worker under independent Windows supervision."""

from __future__ import annotations

import argparse
import ctypes
import json
import subprocess
import sys
import time
from datetime import datetime, timezone

import win32api
import win32con
import win32event
import win32gui
import win32process


def emit(event, pid, **details):
    record = {
        "event": event,
        "pid": pid,
        "time": datetime.now(timezone.utc).isoformat(),
        **details,
    }
    print("SW_WATCHDOG " + json.dumps(record, ensure_ascii=False), file=sys.stderr, flush=True)


def window_status(pid):
    """Return True/False for visible windows, or None when no window is observable."""
    windows = []

    def collect(hwnd, _):
        if win32gui.IsWindowVisible(hwnd) and win32process.GetWindowThreadProcessId(hwnd)[1] == pid:
            windows.append(hwnd)
        return True

    win32gui.EnumWindows(collect, None)
    if not windows:
        return None
    is_hung = ctypes.windll.user32.IsHungAppWindow
    is_hung.argtypes = [ctypes.c_void_p]
    is_hung.restype = ctypes.c_int
    return not any(is_hung(hwnd) for hwnd in windows)


def stop_worker(worker):
    if worker.poll() is None:
        worker.terminate()
        worker.wait(timeout=10)


def supervise(pid, command, poll_interval=2.0, hang_warning=30.0, timeout=300.0, report_interval=30.0):
    """COMワーカーを実行し，別プロセスで死活・GUI応答・経過時間を発報する．"""
    if min(poll_interval, hang_warning, timeout, report_interval) <= 0:
        raise ValueError("監視間隔と期限は正の値を指定する")
    # A process handle tracks the original process even if Windows reuses its PID.
    try:
        handle = win32api.OpenProcess(win32con.SYNCHRONIZE, False, pid)
    except Exception as exc:
        emit("target_unavailable", pid, error=str(exc))
        return 70

    worker = None
    try:
        if win32event.WaitForSingleObject(handle, 0) == win32event.WAIT_OBJECT_0:
            emit("target_exited", pid)
            return 70

        worker = subprocess.Popen(command)
        emit("monitor_started", pid, worker_pid=worker.pid, timeout_seconds=timeout)
        start = time.monotonic()
        next_report = start + report_interval
        unresponsive_since = None
        warned = False
        observation = None

        while True:
            if win32event.WaitForSingleObject(handle, 0) == win32event.WAIT_OBJECT_0:
                emit("target_exited", pid, worker_pid=worker.pid)
                stop_worker(worker)
                return 70

            result = worker.poll()
            if result is not None:
                emit("worker_finished", pid, exit_code=result)
                return result

            now = time.monotonic()
            if now - start >= timeout:
                emit("worker_timeout", pid, elapsed_seconds=round(now - start, 1))
                stop_worker(worker)
                return 71

            if now >= next_report:
                emit("worker_still_running", pid, elapsed_seconds=round(now-start, 1))
                next_report = now + report_interval

            try:
                responsive = window_status(pid)
            except Exception as exc:
                if observation != "probe_error":
                    emit("window_probe_error", pid, error=str(exc))
                observation = "probe_error"
                responsive = None

            if responsive is False:
                observation = "visible"
                if unresponsive_since is None:
                    unresponsive_since = now
                if not warned and now - unresponsive_since >= hang_warning:
                    emit("window_unresponsive", pid, seconds=round(now - unresponsive_since, 1))
                    warned = True
            elif responsive is True:
                observation = "visible"
                if warned:
                    emit("window_recovered", pid)
                unresponsive_since = None
                warned = False
            else:
                # Hidden or isolated CAD may have no observable window.
                if observation not in ("missing", "probe_error"):
                    emit("window_not_observable", pid)
                    observation = "missing"
                unresponsive_since = None
                warned = False

            time.sleep(poll_interval)

    finally:
        if worker is not None:
            stop_worker(worker)
        win32api.CloseHandle(handle)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pid", type=int, required=True)
    parser.add_argument("--poll-interval", type=float, default=2.0)
    parser.add_argument("--hang-warning", type=float, default=30.0)
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--report-interval", type=float, default=30.0)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    options = parser.parse_args(argv)
    command = options.command
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        parser.error("specify a worker command after --")
    if options.pid <= 0 or min(options.poll_interval, options.hang_warning, options.timeout, options.report_interval) <= 0:
        parser.error("PID and timing values must be positive")
    return supervise(options.pid, command, options.poll_interval, options.hang_warning, options.timeout, options.report_interval)


if __name__ == "__main__":
    raise SystemExit(main())
