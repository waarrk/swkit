"""手で設計したアセンブリ・部品の図を書き出す（読み取り専用で開き，保存しない）．

    python -m swkit.views <アセンブリ> --list [--depth N]
    python -m swkit.views <アセンブリ> <出力.png> [--view tri] [--hide 名前,...] [--focus 名前,...] [--zoomout N]
    python -m swkit.views --jobs <views.json> [出力名の一部 ...]

--list   構成部品の名前を木の形で出す（--hide と --focus に書く名前を探す）．
--hide   隠す構成部品．名前の頭で選ぶ（「カバー」は「カバー-1」「カバー-2」に当たる）．
         サブアセンブリの中の部品は「親-1/子」と書く（トップアセンブリで台車の天板だけを外す，など）．
--focus  寄せる構成部品．まわりの部品は見せたまま，その部品の範囲に寄せてから --zoomout 段引く（人が触る操作部の拡大）．
         省くと，隠した部品を除いた範囲に寄せる．
--view   front, back, left, right, top, bottom, iso, tri．
--jobs   図の一覧を JSON で渡す．[{"asm": ..., "hide": [...], "focus": [...], "zoomout": 1,
         "shots": [["tri", "ユニット/図の名前"], ...]}, ...]．asm と出力は JSON の場所からの相対でよい．
         引数を付けると，出力名にその文字を含む図だけを撮る．

背景のグラデーションを除いて余白を切る．開いていなかった文書は撮り終えたら閉じ，開いていた文書は隠した部品を戻す．
SOLIDWORKS を操作するほかのスクリプトと同時に走らせない．
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import pythoncom
import win32com.client as wc

from .config import PROGID

VIEWS = {"front": 1, "back": 2, "left": 3, "right": 4, "top": 5, "bottom": 6, "iso": 7, "tri": 8}
DOC_TYPE = {".sldprt": 1, ".sldasm": 2}


def crop(path, pad=24, level=185):
    """背景のグラデーションより暗い画素の範囲に切る．"""
    from PIL import Image, ImageOps
    im = Image.open(path).convert("RGB")
    box = ImageOps.grayscale(im).point(lambda v: 255 if v < level else 0).getbbox()
    if box:
        x0, y0, x1, y1 = box
        im = im.crop((max(0, x0 - pad), max(0, y0 - pad), min(im.width, x1 + pad), min(im.height, y1 + pad)))
    im.save(path)


def components(root, names=None):
    """構成部品を返す．names を渡すと，サブアセンブリの中は names のどれかが「親-1/子」で中を指すときだけたどる．
    names を渡さないと全部たどる．"""
    for c in root.GetChildren or ():
        yield c
        if names is None or any(n.startswith(c.Name2 + "/") for n in names):
            yield from components(c, names)


@contextmanager
def busy(app):
    """連続した API 呼び出しの間，CommandInProgress を真にする．

    文書を開いている SOLIDWORKS は，プロセスの外からの呼び出し 1 回に 10 ms 以上かかる（画面の空き時間の処理を待つ）．
    真にすると 0.3 ms ほどになり，フィーチャや構成部品をたどる処理が数十倍速くなる．画像を撮る間は使わない．
    """
    prev = app.CommandInProgress
    app.CommandInProgress = True
    try:
        yield
    finally:
        app.CommandInProgress = prev


def _match(name, heads):
    return any(name.startswith(h) for h in heads)


class Camera:
    """SOLIDWORKS につないで図を撮る．同じ文書の図はまとめて 1 回開いて撮る．"""

    def __init__(self, app=None):
        self.app = app or wc.Dispatch(PROGID)
        self.none = wc.VARIANT(pythoncom.VT_DISPATCH, None)
        self.held = None                                            # run の間に開いた文書（撮り終えるまで閉じない）
        for _ in range(240):                                        # 起動したばかりなら，起動し終わるまで待つ
            try:
                if self.app.StartupProcessCompleted:
                    break
            except pythoncom.com_error:
                pass
            time.sleep(0.5)
        self.app.Visible = True                                     # 画像の書き出しには画面が要る
        self.app.FrameState = 1                                     # 窓を最大化する（画像の大きさを PC ごとにそろえる）

    def _open(self, path):
        err = wc.VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
        warn = wc.VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
        opened = {d.GetPathName.lower() for d in (self.app.GetDocuments or ())}
        path = Path(path).resolve()
        if self.held is not None and str(path).lower() in self.held:     # この run で開いた文書は開き直さない
            doc = self.held[str(path).lower()]
            self.app.ActivateDoc3(doc.GetTitle, False, 0, err)
            return doc, True
        doc = self.app.OpenDoc6(str(path), DOC_TYPE[Path(path).suffix.lower()], 1 | 2, "", err, warn)   # 表示なし・読み取り専用
        if doc is None:
            raise RuntimeError(f"開けない: {path} err={err.value}（同じ名前の別の文書が開いていると 65536）")
        self.app.ActivateDoc3(doc.GetTitle, False, 0, err)
        return doc, str(path).lower() in opened

    def tree(self, path, depth=None):
        """構成部品の名前を木の形で返す（行のリスト）．"""
        doc, was_open = self._open(path)
        lines = []

        def walk(c, level):
            for k in c.GetChildren or ():
                mark = "" if k.GetSuppression2 != 0 else "（抑制）"
                lines.append("  " * level + k.Name2 + mark)
                if depth is None or level + 1 < depth:
                    walk(k, level + 1)
        if Path(path).suffix.lower() == ".sldasm":
            walk(doc.GetActiveConfiguration.GetRootComponent3(True), 0)
        if not was_open:
            self.app.CloseDoc(doc.GetTitle)
        return lines

    def bounds(self, path, hide=()):
        """隠す部品を除いた，見えている部品の範囲 (lo, hi)（m，アセンブリの座標）．"""
        doc, was_open = self._open(path)
        _, _, lo, hi = self._scan(doc, path, list(hide), [], select=False)
        if not was_open:
            self.app.CloseDoc(doc.GetTitle)
        return lo, hi

    def _scan(self, doc, path, hide, focus, select=True):
        """隠す部品を選び，寄せる部品と範囲を返す: (寄せる部品, 隠した部品, lo, hi)．
        抑制した部品と，もともと隠れている部品は範囲に入れない．"""
        lo, hi, keep, hidden = [1e9] * 3, [-1e9] * 3, [], []
        if Path(path).suffix.lower() != ".sldasm":
            b = doc.GetPartBox(True)
            return keep, hidden, list(b[:3]), list(b[3:])
        for c in components(doc.GetActiveConfiguration.GetRootComponent3(True), hide + focus):
            if _match(c.Name2, [h + "/" for h in hide + focus]):
                continue                                            # 中の部品を指定したサブアセンブリそのものは数えない
            if _match(c.Name2, hide):
                if c.Visible and select:
                    c.Select4(True, self.none, False)
                    hidden.append(c)
                continue
            if focus and not _match(c.Name2, focus):
                continue
            keep.append(c)
            b = c.GetBox(False, False) if c.Visible and c.GetSuppression2 != 0 else None
            if b:
                lo = [min(lo[i], b[i]) for i in range(3)]
                hi = [max(hi[i], b[i + 3]) for i in range(3)]
        missing = [n for n in hide + focus if not any(_match(c.Name2, [n]) for c in components(
            doc.GetActiveConfiguration.GetRootComponent3(True), hide + focus))]
        if missing:
            print(f"見つからない構成部品: {missing}（--list で名前を確かめる）", file=sys.stderr)
        return keep, hidden, lo, hi

    def shoot(self, path, shots, hide=(), focus=(), zoomout=1, fit_shown=False, trim=True):
        """shots: [(向き, 出力のパス)]．書き出したパスのリストを返す．
        fit_shown: 見えている構成部品を選んで寄せる（全体表示は見えないスケッチや基準まで範囲に入れることがある）．
        trim: 背景の余白を切る．
        撮ったときの向きごとの画面の倍率を self.scale に残す（画像の画素の大きさは倍率に比例する）．"""
        self.scale = {}
        doc, was_open = self._open(path)
        hide, focus = list(hide), list(focus)
        keep, hidden, lo, hi = self._scan(doc, path, hide, focus)
        if hidden:
            doc.HideComponent2()
        doc.ClearSelection2(True)
        doc.SetUserPreferenceToggle(198, True)                      # 基準面・軸・スケッチを隠す
        out = []
        for view, name in shots:
            doc.ShowNamedView2("", VIEWS[view])
            doc.GraphicsRedraw2()
            doc.ViewZoomtofit2()
            if fit_shown and keep:
                for c in keep:
                    if c.Visible and c.GetSuppression2 != 0:
                        c.Select4(True, self.none, False)
                doc.ViewZoomToSelection()
                doc.ClearSelection2(True)
            elif focus and keep:                                    # 寄せる部品を選んで寄せ，引いてまわりも入れる
                for c in keep:
                    c.Select4(True, self.none, False)
                doc.ViewZoomToSelection()
                doc.ClearSelection2(True)
                for _ in range(zoomout):
                    doc.ViewZoomout()
            elif hidden and keep:
                doc.ViewZoomTo2(*lo, *hi)                           # 隠した部品を除いた範囲に寄せる
            self.scale[view] = doc.ActiveView.Scale2
            p = Path(name)
            p.parent.mkdir(parents=True, exist_ok=True)
            doc.SaveAs3(str(p), 0, 2)
            if trim:
                crop(p)
            out.append(p)
            print(p)
        if was_open or self.held is not None:                       # 開いていた・続けて使う文書は元の見え方に戻す
            for c in hidden:
                c.Select4(True, self.none, False)
            if hidden:
                doc.ShowComponent2()
            doc.ClearSelection2(True)
        self._release(doc, was_open, path)
        return out

    def _release(self, doc, was_open, path):
        """撮り終えた文書を閉じる．run の間は閉じずに控え，run の終わりに閉じる（同じアセンブリを何度も開かない）．"""
        key = str(Path(path).resolve()).lower()
        if self.held is not None and key not in self.before:       # run の始めに開いていなかった文書は最後に閉じる
            self.held[key] = doc                                    # （親のアセンブリの中に読み込まれていた子も含む）
        elif not was_open:
            self.app.CloseDoc(doc.GetTitle)

    def run(self, jobs, out_dir, want=(), base=None):
        """jobs: [{"asm", "shots", "hide", "focus", "zoomout"}]．出力は out_dir/<名前>.png．
        want を渡すと，出力名にそのどれかを含む図だけを撮る．同じアセンブリの図は並びに関わらずまとめて撮る．"""
        base, out_dir, done = Path(base or "."), Path(out_dir), []
        groups = {}                                                 # 同じアセンブリの図をまとめ，1 回開いて続けて撮る
        for j in jobs:
            shots = [(v, out_dir / f"{n}.png") for v, n in j["shots"] if not want or any(w in n for w in want)]
            if shots:
                groups.setdefault(str((base / j["asm"]).resolve()).lower(), []).append((j, shots))
        for items in groups.values():
            # 次のアセンブリへ移る前に閉じる（親のアセンブリに読み込まれたまま子を開くと，親の中で解いた位置で写る）
            self.held = {}
            self.before = {d.GetPathName.lower() for d in (self.app.GetDocuments or ())}
            try:
                for j, shots in items:
                    done += self.shoot(base / j["asm"], shots, j.get("hide", ()), j.get("focus", ()), j.get("zoomout", 1))
            finally:
                for doc in self.held.values():
                    try:
                        self.app.CloseDoc(doc.GetTitle)
                    except pythoncom.com_error:
                        pass
                self.held = None
        return done


def ink_box(path, level=185):
    """背景より暗い画素の範囲（left, top, right, bottom）．"""
    from PIL import Image, ImageOps
    return ImageOps.grayscale(Image.open(path).convert("RGB")).point(lambda v: 255 if v < level else 0).getbbox()


def side_by_side(paths, labels, out, factors=None, gap=40, font_size=28):
    """余白を切った図を，factors の比で縮めて横に並べ，上に名前を入れる．"""
    from PIL import Image, ImageDraw, ImageFont
    ims = []
    for p, f in zip(paths, factors or [1.0] * len(paths)):
        im = Image.open(p).convert("RGB")
        if abs(f - 1) > 1e-3:
            im = im.resize((max(1, round(im.width * f)), max(1, round(im.height * f))), Image.LANCZOS)
        ims.append(im)
    try:
        font = ImageFont.truetype("meiryo.ttc", font_size)
    except OSError:
        font = ImageFont.load_default()
    head = font_size + 20
    w, h = max(im.width for im in ims), max(im.height for im in ims)
    sheet = Image.new("RGB", (w * len(ims) + gap * (len(ims) - 1), h + head), "white")
    draw = ImageDraw.Draw(sheet)
    for i, (im, label) in enumerate(zip(ims, labels)):
        x = i * (w + gap)
        sheet.paste(im, (x + (w - im.width) // 2, head + (h - im.height) // 2))
        tw = draw.textlength(label, font=font)
        draw.text((x + (w - tw) / 2, 8), label, fill="black", font=font)
        if i:
            draw.line([(x - gap // 2, head), (x - gap // 2, head + h)], fill=(160, 160, 160), width=2)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)
    return Path(out)


def compare(cam, models, views, out_dir, name, tmp=None):
    """軸の向きが同じモデル（生成したものと，人が作り直したものなど）を，同じ向き・同じ倍率で撮って並べる．

    models: [(名前, パス, 隠す部品)]．views: ["tri", "front", ...]．出力は out_dir/<name>_<向き>.png．
    それぞれ見えている部品に寄せて撮り，撮ったときの画面の倍率の比で画像を縮めてそろえるので，大きさの違いがそのまま見える．
    原点の位置が違ってもよい（軸の向きは同じであること）．
    """
    import tempfile
    tmp = Path(tmp or tempfile.mkdtemp())
    shots, scales = {}, []
    for k, (_, path, hide) in enumerate(models):
        for p in cam.shoot(path, [(v, tmp / f"{k}_{v}.png") for v in views], hide, fit_shown=True):
            shots.setdefault(p.stem.split("_", 1)[1], []).append(p)
        scales.append(cam.scale)
    return [side_by_side(shots[v], [m[0] for m in models], Path(out_dir) / f"{name}_{v}.png",
                         [min(sc[v] for sc in scales) / sc[v] for sc in scales]) for v in views]


def main():
    ap = argparse.ArgumentParser(description="アセンブリ・部品の図を書き出す（読み取り専用，保存しない）")
    ap.add_argument("model", nargs="?", help="アセンブリか部品")
    ap.add_argument("out", nargs="*", help="出力の PNG（--jobs のときは出力名の絞り込み）")
    ap.add_argument("--list", action="store_true", help="構成部品の名前を木の形で出す")
    ap.add_argument("--depth", type=int, help="--list でたどる深さ")
    ap.add_argument("--view", default="tri", choices=VIEWS)
    ap.add_argument("--hide", default="", help="隠す構成部品の名前の頭（カンマ区切り）．中の部品は 親-1/子")
    ap.add_argument("--focus", default="", help="寄せる構成部品の名前の頭（カンマ区切り）")
    ap.add_argument("--zoomout", type=int, default=1)
    ap.add_argument("--jobs", help="図の一覧（JSON）")
    a = ap.parse_args()
    cam = Camera()
    if a.jobs:
        jobs = Path(a.jobs)
        want = ([a.model] if a.model else []) + a.out
        cam.run(json.loads(jobs.read_text(encoding="utf-8")), jobs.parent, want, base=jobs.parent)
        return
    if not a.model:
        ap.error("アセンブリか --jobs を指定する")
    if a.list:
        print("\n".join(cam.tree(a.model, a.depth)))
        return
    if len(a.out) != 1:
        ap.error("出力の PNG を 1 つ指定する")
    split = lambda s: [x for x in s.split(",") if x]
    cam.shoot(a.model, [(a.view, a.out[0])], split(a.hide), split(a.focus), a.zoomout)


if __name__ == "__main__":
    main()
