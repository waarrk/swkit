"""画像の対象文書と書き出し結果を照合する．"""
from pathlib import Path
import math

from .core import call0


def check_image(path, minimum_deviation=4.0):
    """画像のサイズと RGB の最大標準偏差を返し，単色に近い出力を拒否する．"""
    from PIL import Image, ImageStat
    if not math.isfinite(minimum_deviation) or minimum_deviation < 0:
        raise ValueError("標準偏差の閾値は非負の有限値")
    with Image.open(path) as img:
        image = img.convert("RGB")
        deviation = max(ImageStat.Stat(image).stddev)
        if deviation <= minimum_deviation:
            raise ValueError(f"画像の画素変化が不足: {deviation}")
        return image.size, deviation


def checked_image(doc, path, view=7, minimum_deviation=4.0):
    """対象文書を確認して画像を書き出し，生成内容を照合する．"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.sw.activate(doc.doc)
    active = call0(doc.sw.app, "ActiveDoc")
    target = call0(doc.doc, "GetPathName") or call0(doc.doc, "GetTitle")
    if not active or (call0(active, "GetPathName") or call0(active, "GetTitle")) != target:
        raise RuntimeError("アクティブ文書が指定と一致しない")
    # Write to an independent path so a stale previous image cannot count as success.
    from tempfile import TemporaryDirectory
    with TemporaryDirectory(dir=path.parent) as folder:
        temporary = Path(folder) / path.name
        call0(doc.doc, "GraphicsRedraw2")
        if not doc.image(temporary, view):
            raise RuntimeError("画像出力失敗")
        active = call0(doc.sw.app, "ActiveDoc")
        if not active or (call0(active, "GetPathName") or call0(active, "GetTitle")) != target:
            raise RuntimeError("画像出力中に対象文書が変化した")
        report = check_image(temporary, minimum_deviation)
        temporary.replace(path)
    return report
