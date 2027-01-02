"""三角形外形と平行移動の掃引包絡を求める．"""
import numpy as np


def mesh_bounds(mesh):
    """三角形配列の最小・最大座標を返す（mm）．"""
    a = np.asarray(mesh, dtype=float)
    if a.ndim != 3 or a.shape[1:] != (3, 3) or not a.size or not np.isfinite(a).all():
        raise ValueError("有限の三角形配列 (N,3,3) を指定する")
    return np.stack((a.min(axis=(0, 1)), a.max(axis=(0, 1))))


def swept_bounds(bounds, start_mm, end_mm):
    """直線移動する境界箱の全行程包絡を返す（mm）．"""
    box = np.asarray(bounds, dtype=float)
    start, end = np.asarray(start_mm, dtype=float), np.asarray(end_mm, dtype=float)
    if (box.shape != (2, 3) or start.shape != (3,) or end.shape != (3,)
            or not np.isfinite(np.r_[box.ravel(), start, end]).all()
            or np.any(box[1] < box[0])):
        raise ValueError("境界箱と始点・終点の有限な3成分を指定する")
    return np.stack((box[0] + np.minimum(start, end), box[1] + np.maximum(start, end)))


def sweep_intervals(moving, fixed, start_mm, end_mm):
    """直線移動する境界箱が固定箱と厳密に重なる行程の割合を返す．候補検査であり実体干渉ではない．"""
    start, end = np.asarray(start_mm, dtype=float), np.asarray(end_mm, dtype=float)
    box = np.asarray(moving, dtype=float)
    swept_bounds(box, start, end)
    delta = end - start
    result = {}
    for name, bounds in fixed.items():
        b = np.asarray(bounds, dtype=float)
        swept_bounds(b, (0, 0, 0), (0, 0, 0))
        lo, hi = 0., 1.
        for i, speed in enumerate(delta):
            left = b[0, i] - box[1, i] - start[i]
            right = b[1, i] - box[0, i] - start[i]
            if speed == 0:
                if not left < 0 < right:
                    lo, hi = 1., 0.
                    break
            else:
                a, z = sorted((left/speed, right/speed))
                lo, hi = max(lo, a), min(hi, z)
        if lo < hi:
            result[name] = (float(lo), float(hi))
    return result
