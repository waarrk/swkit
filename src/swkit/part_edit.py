"""部品の指定フィーチャを保存せず差し替え，穴形状を照合する．"""
import math

from .core import call0


def replace_body_feature(doc, feature_name, body, expected_body_count=1):
    """指定フィーチャのソリッドを差し替える．依存フィーチャがある場合は拒否する．"""
    feature = doc.FeatureByName(feature_name)
    if not feature or call0(feature, "GetChildren"):
        raise ValueError("依存フィーチャのない既存フィーチャを指定する")
    if expected_body_count < 1 or len(doc.GetBodies2(0, False) or ()) != expected_body_count:
        raise ValueError("置換前のソリッド数が想定と異なる")
    new_body = call0(body, "Copy")
    if not new_body:
        raise RuntimeError("ソリッドをコピーできない")
    doc.ClearSelection2(True)
    try:
        if not feature.Select2(False, 0) or not doc.Extension.DeleteSelection2(0):
            raise RuntimeError(f"指定フィーチャの削除失敗: {feature_name}")
        new_feature = doc.CreateFeatureFromBody3(new_body, False, 0)
        if not new_feature:
            raise RuntimeError("ソリッド置換失敗．保存せず元文書を再読込する")
        new_feature.Name = feature_name
        if (not call0(doc, "EditRebuild3")
                or len(doc.GetBodies2(0, False) or ()) != expected_body_count):
            raise RuntimeError("置換後の再構築またはソリッド数不一致．保存前に確認する")
        return new_feature
    finally:
        doc.ClearSelection2(True)


def cylinder_dimensions(feature, axis, tolerance=1e-6):
    """指定方向の円筒面の中心線位置・径・軸方向範囲を mm で返す．"""
    if axis not in (0, 1, 2):
        raise ValueError("軸は X/Y/Z の番号を指定する")
    other = [i for i in range(3) if i != axis]
    result = []
    for face in call0(feature, "GetFaces") or ():
        surface = call0(face, "GetSurface")
        if not surface or not call0(surface, "IsCylinder"):
            continue
        c = call0(surface, "CylinderParams")
        if not c or abs(abs(c[3+axis]) - 1) > tolerance or any(abs(c[3+i]) > tolerance for i in other):
            continue
        b = call0(face, "GetBox")
        if not b:
            continue
        result.append((tuple(c[i]*1000 for i in other), 2000*c[6],
                       (b[axis]*1000, b[axis+3]*1000)))
    return result


def check_holes(feature, axis, expected, tolerance_mm=0.05):
    """期待する（中心2成分，径，軸方向範囲）と実体円筒面を照合し，不一致を返す．"""
    if not math.isfinite(tolerance_mm) or tolerance_mm < 0:
        raise ValueError("非負の有限の許容差を指定する")
    actual = cylinder_dimensions(feature, axis)
    missing = []
    for center, diameter, span in expected:
        if (len(center) != 2 or len(span) != 2 or diameter <= 0 or span[1] <= span[0]
                or not all(math.isfinite(x) for x in (*center, diameter, *span))):
            raise ValueError("穴中心，径，軸方向範囲を指定する")
        candidates = [(d, s) for c, d, s in actual if math.dist(c, center) <= tolerance_mm]
        if not any(abs(d-diameter) <= tolerance_mm and
                   max(abs(a-b) for a, b in zip(s, span)) <= tolerance_mm
                   for d, s in candidates):
            missing.append(((center, diameter, span), candidates))
    return missing
