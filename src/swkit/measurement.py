"""既存部品を読み取って計測する。入力長さは mm、質量は kg。"""
import math

from .core import M, _byref_int, _dbl_array, call0

SWBODYINTERSECT = 15901
# swBodyOperationError_e（SOLIDWORKS API Help 2024，swconst）: NoError, DisjointBodies, EmptyBody, NoIntersect
NO_COMMON_VOLUME = (0, 5, 6, 1067)


def _part(c):
    if call0(c, "IsSuppressed"):
        raise ValueError(f"抑制中: {c.Name2}")
    doc = call0(c, "GetModelDoc2")
    if not doc or call0(doc, "GetType") != 1 or not c.Transform2:
        raise ValueError(f"解決済みの部品を指定してください: {c.Name2}")
    if doc.ConfigurationManager.ActiveConfiguration.Name != c.ReferencedConfiguration:
        raise ValueError(f"参照構成が異なります: {c.Name2}")
    return doc


def _transform(c):
    t = tuple(c.Transform2.ArrayData)
    if not math.isclose(t[12], 1.0):
        raise ValueError("拡大縮小された構成部品は対象外です")
    return t


def _copy(app, c, delta):
    bodies = _part(c).GetBodies2(0, False) or ()
    if len(bodies) != 1:
        raise ValueError("単一ソリッド部品を指定してください")
    t = list(_transform(c))
    if len(delta) != 3 or not all(map(math.isfinite, delta)):
        raise ValueError("変位は有限な3成分で指定してください")
    for i, mm in enumerate(delta):
        t[9+i] += mm / 1000
    body = call0(bodies[0], "Copy")
    transform = M(call0(app, "GetMathUtility"), "CreateTransform", _dbl_array(t))
    if not body.ApplyTransform(transform):
        raise RuntimeError("ソリッドの座標変換に失敗しました")
    return body


def interference_at(app, moving, fixed, delta_mm):
    """組立座標で仮想移動した部品と固定部品の共通体積（mm³）を返す。"""
    a = _copy(app, moving, delta_mm)
    b = _copy(app, fixed, (0, 0, 0))
    err = _byref_int()
    result = M(a, "Operations2", SWBODYINTERSECT, b, err)
    if err.value in NO_COMMON_VOLUME and not result:
        return 0.0
    if err.value or not result:
        raise RuntimeError(f"共通体積の計算失敗: {err.value}")
    return sum(body.GetMassProperties(1)[3] for body in result) * 1e9


def port_faces(feature):
    """円筒・円すいの面、種別、概略境界箱（モデル座標 mm）を列挙する。"""
    for face in call0(feature, "GetFaces") or ():
        surface = call0(face, "GetSurface")
        if call0(surface, "IsCylinder"):
            kind = "cylinder"
        elif call0(surface, "IsCone"):
            kind = "cone"
        else:
            continue
        yield face, kind, tuple(v * 1000 for v in call0(face, "GetBox"))


def corner_edges(body, length_mm, midpoint_mm, tol_mm=0.001):
    """板厚方向など、長さと中点が指定範囲に入る直線エッジをすべて返す。"""
    if length_mm <= 0 or tol_mm < 0 or len(midpoint_mm) != 3:
        raise ValueError("長さ・許容差・中点を確認してください")
    matches = []
    for edge in call0(body, "GetEdges") or ():
        if not call0(call0(edge, "GetCurve"), "IsLine"):
            continue
        a, b = [call0(call0(edge, method), "GetPoint")
                for method in ("GetStartVertex", "GetEndVertex")]
        mid = [(x+y)*500 for x, y in zip(a, b)]
        if (abs(math.dist(a, b)*1000 - length_mm) <= tol_mm
                and math.dist(mid, midpoint_mm) <= tol_mm):
            matches.append(edge)
    return matches


def mass_groups(groups):
    """同一組立の区分名→部品列から区分別の（質量 kg、重心 mm）を返す。"""
    totals = {}
    seen = set()
    for label, parts in groups.items():
        mass = 0.0
        moment = [0.0]*3
        for c in parts:
            if c.Name2 in seen:
                raise ValueError(f"重複指定: {c.Name2}")
            seen.add(c.Name2)
            prop = call0(_part(c).Extension, "CreateMassProperty")
            if not prop:
                raise ValueError(f"質量特性を取得できません: {c.Name2}")
            prop.UseSystemUnits = True
            kg = prop.Mass
            if kg <= 0 or not math.isfinite(kg):
                raise ValueError(f"質量を確認してください: {c.Name2}")
            xyz = prop.CenterOfMass
            t = _transform(c)
            for i in range(3):
                moment[i] += kg * (t[9+i] + sum(xyz[j]*t[3*j+i] for j in range(3)))
            mass += kg
        totals[label] = (mass, tuple(x*1000/mass for x in moment) if mass else None)
    return totals
