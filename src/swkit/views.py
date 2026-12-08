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


def _match(name, heads):
    return any(name.startswith(h) for h in heads)


class Camera:
    """SOLIDWORKS につないで図を撮る．同じ文書の図はまとめて 1 回開いて撮る．"""

    def __init__(self, app=None):
        self.app = app or wc.Dispatch(PROGID)
        self.none = wc.VARIANT(pythoncom.VT_DISPATCH, None)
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

    def shoot(self, path, shots, hide=(), focus=(), zoomout=1):
        """shots: [(向き, 出力のパス)]．書き出したパスのリストを返す．"""
        doc, was_open = self._open(path)
        hide, focus = list(hide), list(focus)
        lo, hi, keep, hidden = [1e9] * 3, [-1e9] * 3, [], []
        if Path(path).suffix.lower() == ".sldasm":
            for c in components(doc.GetActiveConfiguration.GetRootComponent3(True), hide + focus):
                if _match(c.Name2, [h + "/" for h in hide + focus]):
                    continue                                        # 中の部品を指定したサブアセンブリそのものは数えない
                if _match(c.Name2, hide):
                    if c.Visible:
                        c.Select4(True, self.none, False)
                        hidden.append(c)
                    continue
                if focus and not _match(c.Name2, focus):
                    continue
                keep.append(c)
                b = c.GetBox(False, False)
                if b:
                    lo = [min(lo[i], b[i]) for i in range(3)]
                    hi = [max(hi[i], b[i + 3]) for i in range(3)]
            missing = [n for n in hide + focus if not any(_match(c.Name2, [n]) for c in components(
                doc.GetActiveConfiguration.GetRootComponent3(True), hide + focus))]
            if missing:
                print(f"見つからない構成部品: {missing}（--list で名前を確かめる）", file=sys.stderr)
            if hidden:
                doc.HideComponent2()
        doc.ClearSelection2(True)
        doc.SetUserPreferenceToggle(198, True)                      # 基準面・軸・スケッチを隠す
        out = []
        for view, name in shots:
            doc.ShowNamedView2("", VIEWS[view])
            doc.GraphicsRedraw2()
            doc.ViewZoomtofit2()
            if focus and keep:                                      # 寄せる部品を選んで寄せ，引いてまわりも入れる
                for c in keep:
                    c.Select4(True, self.none, False)
                doc.ViewZoomToSelection()
                doc.ClearSelection2(True)
                for _ in range(zoomout):
                    doc.ViewZoomout()
            elif hidden and keep:
                doc.ViewZoomTo2(*lo, *hi)                           # 隠した部品を除いた範囲に寄せる
            p = Path(name)
            p.parent.mkdir(parents=True, exist_ok=True)
            doc.SaveAs3(str(p), 0, 2)
            crop(p)
            out.append(p)
            print(p)
        if was_open:                                                # 開いていた文書は元の見え方に戻す
            for c in hidden:
                c.Select4(True, self.none, False)
            if hidden:
                doc.ShowComponent2()
            doc.ClearSelection2(True)
        else:
            self.app.CloseDoc(doc.GetTitle)
        return out

    def run(self, jobs, out_dir, want=(), base=None):
        """jobs: [{"asm", "shots", "hide", "focus", "zoomout"}]．出力は out_dir/<名前>.png．
        want を渡すと，出力名にそのどれかを含む図だけを撮る．"""
        base, out_dir, done = Path(base or "."), Path(out_dir), []
        for j in jobs:
            shots = [(v, out_dir / f"{n}.png") for v, n in j["shots"] if not want or any(w in n for w in want)]
            if shots:
                done += self.shoot(base / j["asm"], shots, j.get("hide", ()), j.get("focus", ()), j.get("zoomout", 1))
        return done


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
