"""明示された既存セッションの文書保存と正常終了を支援する．"""
from pathlib import Path
import subprocess
import sys
import time

import win32api
import win32con
import win32event

from .core import _byref_int, call0
from .session import attach


def open_documents(app):
    """文書のパスと未保存フラグを列挙する．"""
    docs = []
    doc = call0(app, "GetFirstDocument")
    while doc is not None:
        docs.append((call0(doc, "GetPathName"), bool(call0(doc, "GetSaveFlag"))))
        doc = call0(doc, "GetNext")
    return docs


def save_documents(app, paths):
    """指定した保存済みパスの文書だけを保存し，エラーを照合する．"""
    docs = []
    for path in map(lambda p: Path(p).resolve(), paths):
        if not path.is_file():
            raise ValueError(f"既存の保存先がない: {path}")
        doc = app.GetOpenDocumentByName(str(path))
        if not doc or Path(call0(doc, "GetPathName")).resolve() != path:
            raise ValueError(f"対象文書を開いていない: {path}")
        docs.append((path, doc))
    results = []
    for path, doc in docs:
        error, warning = _byref_int(), _byref_int()
        if call0(doc, "GetSaveFlag"):
            if not doc.Save3(1, error, warning) or error.value or call0(doc, "GetSaveFlag"):
                raise RuntimeError(f"保存に失敗: {path}, {error.value}")
        results.append((path, warning.value))
    return results


def exit_session(pid, year, timeout=60.0):
    """指定PIDと版を照合し，全文書の未保存がない場合だけ正常終了する．"""
    if timeout <= 0:
        raise ValueError("正の待機時間を指定する")
    app = attach(pid=pid, year=year)
    dirty = [path for path, flag in open_documents(app) if flag]
    if dirty:
        raise RuntimeError(f"未保存文書がある: {dirty}")
    handle = win32api.OpenProcess(win32con.SYNCHRONIZE, False, pid)
    try:
        call0(app, "ExitApp")
        if win32event.WaitForSingleObject(handle, round(timeout*1000)) != win32event.WAIT_OBJECT_0:
            raise TimeoutError("正常終了を確認できない")
    finally:
        win32api.CloseHandle(handle)


def restart_session(pid, year, executable, timeout=60.0):
    """指定セッションを正常終了し，明示した実行ファイルから起動してPIDを返す．"""
    executable = Path(executable).resolve()
    if not executable.is_file() or executable.name.lower() != "sldworks.exe":
        raise ValueError("SOLIDWORKS の実行ファイルを指定する")
    from .cli import installed_solidworks
    if not any(y == year and Path(exe).resolve() == executable for _, y, exe in installed_solidworks()):
        raise ValueError("実行ファイルの登録版が指定版と一致しない")
    exit_session(pid, year, timeout)
    worker = subprocess.Popen([str(executable)])
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if worker.poll() is not None:
            raise RuntimeError("SOLIDWORKS 起動プロセスが終了した")
        try:
            probe = subprocess.run([sys.executable, "-c",
                                    "from swkit.session import attach; import sys; attach(int(sys.argv[1]), int(sys.argv[2]))",
                                    str(worker.pid), str(year)],
                                   capture_output=True, timeout=min(3., max(.01, deadline-time.monotonic())))
            if probe.returncode == 0:
                return worker.pid
        except subprocess.TimeoutExpired:
            pass
        time.sleep(min(1., max(0., deadline-time.monotonic())))
    raise TimeoutError(f"起動後の接続を確認できない: {worker.pid}")
