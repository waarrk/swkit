"""起動済みの SOLIDWORKS に限定して接続する。"""
from dataclasses import dataclass
import re

import pythoncom
from win32com.client import dynamic

from .core import call0


@dataclass(frozen=True)
class Session:
    """起動中のプロセスとアクティブ文書。"""
    pid: int
    revision: str
    document: str
    app: object

    @property
    def year(self):
        """SOLIDWORKS のリリース年。"""
        return 1992 + int(self.revision.split(".")[0])


def sessions(pid=None):
    """ROT の PID 付き登録を列挙する。新規起動・設定変更・文書操作は行わない。応答しない登録と PID の合わない登録は除く。"""
    rot = pythoncom.GetRunningObjectTable()
    ctx = pythoncom.CreateBindCtx(0)
    found = []
    for mon in rot.EnumRunning():
        name = mon.GetDisplayName(ctx, None)
        match = re.fullmatch(r"!?SolidWorks_PID_(\d+)", name, re.I)
        if not match or (pid is not None and int(match[1]) != pid):
            continue
        try:
            obj = rot.GetObject(mon).QueryInterface(pythoncom.IID_IDispatch)
            app = dynamic.Dispatch(obj)
            actual = call0(app, "GetProcessID")
        except pythoncom.com_error:
            continue
        if actual != int(match[1]):
            continue
        doc = app.ActiveDoc
        title = (call0(doc, "GetPathName") or call0(doc, "GetTitle")) if doc else ""
        found.append(Session(actual, call0(app, "RevisionNumber"), title, app))
    return found


def attach(pid=None, year=None):
    """条件に一致する既存セッションが1件のときだけ COM アプリケーションを返す。"""
    current = sessions(pid)
    matches = [s for s in current if (pid is None or s.pid == pid)
               and (year is None or s.year == year)]
    if len(matches) != 1:
        raise LookupError(f"接続候補 {len(matches)} 件 (pid={pid}, year={year}) "
                          f"照合した PID と版: {[(s.pid, s.year) for s in current]}")
    return matches[0].app
