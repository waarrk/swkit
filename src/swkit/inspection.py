"""既存アセンブリの部品特定、編集前後の比較、ツリーの整理。"""
from dataclasses import dataclass
import math

import pythoncom
from win32com.client import VARIANT

from .core import call0


def component(doc, name, direct=False):
    """直下限定、階層パス指定、または一意な末尾名で部品を取得する。"""
    hits = []
    for c in doc.GetComponents(direct) or ():
        path = c.Name2
        if direct and "/" in path:
            continue
        if (path if direct or "/" in name else path.rsplit("/", 1)[-1]) == name:
            hits.append(c)
    if len(hits) != 1:
        raise LookupError(f"{name}: 候補 {[c.Name2 for c in hits]}")
    return hits[0]


def _walk(obj, method):
    while obj is not None:
        yield obj
        obj = call0(obj, method)


def _diagnostic(f):
    warning = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_BOOL, False)
    code = f.GetErrorCode2(warning)
    if code:
        return (f.Name, call0(f, "GetTypeName2"), code, bool(warning.value))


def diagnostics(doc):
    """直下のフィーチャーと合致を調べ、名前・種類・エラーコード・警告フラグを返す。"""
    issues = []
    for f in _walk(call0(doc, "FirstFeature"), "GetNextFeature"):
        if item := _diagnostic(f):
            issues.append(item)
        if call0(f, "GetTypeName2") == "MateGroup":
            for child in _walk(call0(f, "GetFirstSubFeature"), "GetNextSubFeature"):
                if item := _diagnostic(child):
                    issues.append(item)
    return issues


@dataclass(frozen=True)
class Placement:
    file: str
    config: str
    suppressed: bool
    transform: tuple | None
    resolved: bool = True


@dataclass
class Snapshot:
    parts: dict[str, Placement]
    issues: list
    direct: bool = False


def snapshot(doc, direct=False):
    """階層パス別に配置・参照・抑制状態と組立の診断結果を取得する。"""
    parts = {}
    for c in doc.GetComponents(direct) or ():
        name = c.Name2
        if name in parts:
            raise ValueError(f"階層パス重複: {name}")
        off = bool(call0(c, "IsSuppressed"))
        t = None if off else c.Transform2
        parts[name] = Placement(call0(c, "GetPathName"), c.ReferencedConfiguration,
                                off, tuple(t.ArrayData[:13]) if t else None,
                                bool(call0(c, "GetModelDoc2")))
    return Snapshot(parts, diagnostics(doc), direct)


def _angle(a, b):
    # A^T B の反対称成分とトレース。微小な回転と 180 度の双方を扱う。
    r = [sum(a[k+i]*b[k+j] for k in (0, 3, 6)) for i in range(3) for j in range(3)]
    sine = math.hypot(r[7]-r[5], r[2]-r[6], r[3]-r[1])
    return math.degrees(math.atan2(sine, r[0]+r[4]+r[8]-1))


def compare(before, after, position_mm=0.001, angle_deg=0.001, exclude=()):
    """差分を種類別に返す。除外は部品の完全パス単位。新しい診断は常に残す。"""
    if before.direct != after.direct:
        raise ValueError("比較範囲が異なります")
    if not all(math.isfinite(x) and x >= 0 for x in (position_mm, angle_deg)):
        raise ValueError("許容差は非負の有限値で指定してください")
    left, right = before.parts, after.parts
    result = {}
    for name in sorted((left.keys() | right.keys()) - set(exclude)):
        a, b = left.get(name), right.get(name)
        if a is None or b is None:
            result.setdefault("added" if a is None else "removed", []).append(name)
        if any(p and not p.suppressed and (p.transform is None or not p.resolved) for p in (a, b)):
            result.setdefault("unresolved", []).append(name)
        if not a or not b:
            continue
        for key in ("file", "config", "suppressed"):
            pair = getattr(a, key), getattr(b, key)
            if pair[0] != pair[1]:
                result.setdefault(key, {})[name] = pair
        x, y = a.transform, b.transform
        if x and y:
            dist = 1000 * math.dist(x[9:12], y[9:12])
            angle = _angle(x, y)
            if dist > position_mm or angle > angle_deg:
                result.setdefault("moved", {})[name] = (dist, angle)
            if x[12] != y[12]:
                result.setdefault("scale", {})[name] = (x[12], y[12])
    new = set(after.issues) - set(before.issues)
    if new:
        result["new_issues"] = sorted(new)
    return result


def group_components(doc, label, names):
    """直下部品を新規フォルダにまとめて所属を照合する。失敗時も保存しない。"""
    names = list(names)
    if (not label or label != label.strip() or set(label) & set("@/")
            or not names or len(set(names)) != len(names) or doc.FeatureByName(label)):
        raise ValueError("前後に空白がなく @ と / を含まない新規フォルダ名と、重複のない部品名が必要です")
    by_name = {}
    for c in doc.GetComponents(True) or ():
        path = c.Name2
        if "/" not in path:
            by_name.setdefault(path, []).append(c)
    invalid = [n for n in names if len(by_name.get(n, ())) != 1]
    if invalid:
        raise LookupError(f"直下で特定できません: {invalid}")
    targets = [by_name[n][0] for n in names]
    doc.ClearSelection2(True)
    try:
        manager = doc.SelectionManager
        for i, c in enumerate(targets):
            if not c.Select4(i > 0, call0(manager, "CreateSelectData"), False):
                raise RuntimeError(f"選択失敗: {names[i]}")
        picked = [manager.GetSelectedObjectsComponent4(i+1, -1).Name2
                  for i in range(manager.GetSelectedObjectCount2(-1))]
        if sorted(picked) != sorted(names):
            raise RuntimeError(f"選択内容不一致: {picked}")
        f = doc.FeatureManager.InsertFeatureTreeFolder2(2)
        if not f:
            raise RuntimeError("フォルダを作成できません")
        f.Name = label
        folder = call0(f, "GetSpecificFeature2")
        actual = [v.Name for v in call0(folder, "GetFeatures") or ()]
        if f.Name != label or sorted(actual) != sorted(names):
            raise RuntimeError(f"作成後の所属不一致: {f.Name} {actual}。保存前に確認してください")
        return f
    finally:
        doc.ClearSelection2(True)
