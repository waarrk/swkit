"""直線と一定半径の円弧で配管経路を計算し，STEPへ書き出す．"""
from dataclasses import dataclass
import math
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np


@dataclass(frozen=True)
class Route:
    """中心線の直線・円弧セグメントと切断長（mm）．"""
    segments: tuple
    length: float
    radius: float


def fillet_route(points_mm, radius_mm):
    """折曲点を指定半径で丸め，接線と円弧中点から経路を求める．"""
    points = np.asarray(points_mm, dtype=float)
    if (points.ndim != 2 or points.shape[1] != 3 or len(points) < 2
            or not np.isfinite(points).all()
            or not math.isfinite(radius_mm) or radius_mm <= 0):
        raise ValueError("有限の3次元点列と正の曲げ半径を指定する")
    delta = np.diff(points, axis=0)
    lengths = np.linalg.norm(delta, axis=1)
    if np.any(lengths <= 1e-9):
        raise ValueError("連続点が一致している")
    directions = delta / lengths[:, None]
    angles, trims = [], np.zeros(len(points))
    for i in range(1, len(points)-1):
        angle = math.acos(float(np.clip(directions[i-1] @ directions[i], -1, 1)))
        if angle >= math.pi - 1e-7:
            raise ValueError("折り返し点は円弧で接続できない")
        angles.append(angle)
        trims[i] = radius_mm * math.tan(angle/2)
    if np.any(lengths - trims[:-1] - trims[1:] < -1e-8):
        raise ValueError("曲げ半径に対する直線長が不足")
    segments = []
    last = points[0]
    length = 0.
    for i, angle in enumerate(angles, 1):
        u, v = directions[i-1], directions[i]
        if angle < 1e-7:
            continue
        a = points[i] - trims[i]*u
        b = points[i] + trims[i]*v
        if np.linalg.norm(a-last) > 1e-8:
            segments.append(("line", tuple(last), tuple(a)))
            length += float(np.linalg.norm(a-last))
        n = (v - math.cos(angle)*u) / math.sin(angle)
        center = a + radius_mm*n
        middle = center - radius_mm*math.cos(angle/2)*n + radius_mm*math.sin(angle/2)*u
        segments.append(("arc", tuple(a), tuple(middle), tuple(b)))
        length += radius_mm*angle
        last = b
    if np.linalg.norm(points[-1]-last) > 1e-8:
        segments.append(("line", tuple(last), tuple(points[-1])))
        length += float(np.linalg.norm(points[-1]-last))
    return Route(tuple(segments), length, radius_mm)


def export_hollow_step(route, outer_diameter_mm, inner_diameter_mm, path):
    """同一中心線から中空ソリッドを生成し体積を照合して STEP を保存する（swkit[tube]）．"""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeWire
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepGProp import BRepGProp
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakePipe
    from OCP.GC import GC_MakeArcOfCircle
    from OCP.GProp import GProp_GProps
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
    from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Pnt

    if (not 0 < inner_diameter_mm < outer_diameter_mm
            or not math.isfinite(outer_diameter_mm) or outer_diameter_mm/2 >= route.radius):
        raise ValueError("管径は 0 < 内径 < 外径，外半径 < 曲げ半径")
    wire = BRepBuilderAPI_MakeWire()
    for kind, *coords in route.segments:
        pts = [gp_Pnt(*[float(x) for x in p]) for p in coords]
        edge = (BRepBuilderAPI_MakeEdge(*pts)
                if kind == "line" else BRepBuilderAPI_MakeEdge(GC_MakeArcOfCircle(*pts).Value()))
        wire.Add(edge.Edge())
    if not wire.IsDone():
        raise RuntimeError("中心線ワイヤを生成できない")
    start = np.array(route.segments[0][1])
    first = route.segments[0]
    if first[0] == "line":
        tangent = np.array(first[2])-start
    else:
        # Arc tangent is perpendicular to its plane's radial vector.
        p1, p2, p3 = map(np.asarray, first[1:])
        u, v = p2-p1, p3-p1
        normal = np.cross(u, v)
        center_offset = (np.dot(u,u)*np.cross(v,normal)+np.dot(v,v)*np.cross(normal,u))/(2*np.dot(normal,normal))
        tangent = np.cross(normal, -center_offset)
    axis = gp_Ax2(gp_Pnt(*map(float, start)), gp_Dir(*map(float, tangent)))

    def solid(diameter):
        circle = gp_Circ(axis, diameter/2)
        profile = BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(circle).Edge()).Wire()
        return BRepOffsetAPI_MakePipe(wire.Wire(), BRepBuilderAPI_MakeFace(profile).Face()).Shape()

    cut = BRepAlgoAPI_Cut(solid(outer_diameter_mm), solid(inner_diameter_mm))
    cut.Build()
    if not cut.IsDone() or not BRepCheck_Analyzer(cut.Shape()).IsValid():
        raise RuntimeError("中空管を生成できない")
    prop = GProp_GProps()
    BRepGProp.VolumeProperties_s(cut.Shape(), prop)
    expected = math.pi * (outer_diameter_mm**2-inner_diameter_mm**2)/4 * route.length
    if not math.isclose(prop.Mass(), expected, rel_tol=0.01):
        raise RuntimeError(f"体積不一致: {prop.Mass()} / {expected}")
    path = Path(path)
    with TemporaryDirectory(dir=path.parent) as folder:
        output = Path(folder)/path.name
        writer = STEPControl_Writer()
        if writer.Transfer(cut.Shape(), STEPControl_AsIs) != IFSelect_RetDone or writer.Write(str(output)) != IFSelect_RetDone:
            raise RuntimeError("STEP書き出し失敗")
        output.replace(path)
    return prop.Mass()
