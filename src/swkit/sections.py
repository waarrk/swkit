"""三角形近似による断面の計測。swkit[sections] を使用する。"""
import numpy as np

from .measurement import _part, _transform


def mesh_mm(component):
    """部品の表示用三角形を組立座標の配列 (N, 3, 3) に変換する（mm）。"""
    data = _part(component).GetTessTriangles(True)
    if data is None or not len(data):
        raise ValueError("三角形を取得できません")
    t = np.asarray(_transform(component))
    vertices = np.asarray(data).reshape(-1, 3, 3)
    return (vertices @ t[:9].reshape(3, 3) + t[9:12]) * 1000


def section_lines(mesh, height_mm, axis=1):
    """断面線 (N, 2, 2) を返す。平面上の頂点は負側に含め、同一平面上の三角形は除く。"""
    a = np.asarray(mesh, dtype=float)
    if a.ndim != 3 or a.shape[1:] != (3, 3) or axis not in (0, 1, 2):
        raise ValueError("三角形配列 (N,3,3) と軸 0, 1, 2 を指定してください")
    if not np.isfinite(a).all() or not np.isfinite(height_mm):
        raise ValueError("有限の座標が必要です")
    b = np.roll(a, -1, axis=1)
    p, q = a[:, :, axis], b[:, :, axis]
    mask = (p > height_mm) != (q > height_mm)
    u = (height_mm - p[mask]) / (q[mask] - p[mask])
    points = a[mask] + (b[mask] - a[mask]) * u[:, None]
    points[u == 1] = b[mask][u == 1]
    lines = np.delete(points, axis, axis=1).reshape(-1, 2, 2)
    lines = lines[np.any(lines[:, 0] != lines[:, 1], axis=1)]
    reverse = ((lines[:, 0, 0] > lines[:, 1, 0]) |
               ((lines[:, 0, 0] == lines[:, 1, 0]) & (lines[:, 0, 1] > lines[:, 1, 1])))
    lines[reverse] = lines[reverse, ::-1]
    return np.unique(lines, axis=0)


def regions(lines, decimals=4):
    """閉領域（面積降順）、切断線、端点が開いた線、不正リングの順に返す。"""
    import shapely as sh

    segments = np.round(np.asarray(lines, dtype=float), decimals)
    if segments.ndim != 3 or segments.shape[1:] != (2, 2):
        raise ValueError("線分配列 (N,2,2) を指定してください")
    polys, cuts, dangles, invalid = sh.polygonize_full(sh.linestrings(segments))
    return (sorted(sh.get_parts(polys), key=lambda p: -p.area),
            list(cuts.geoms), list(dangles.geoms), list(invalid.geoms))
