"""2 つの設計（生成したものと，人が作り直したものなど）を同じ物差しで測って比べる（読み取り専用．何も保存しない）．

    python -m swkit.compare <A.SLDASM> [<B.SLDASM>] [--labels A,B] [--out フォルダ] [--hide 名前,...]
                            [--purchased 00_既製品,...] [--leaf 文字列,...] [--views tri,front]

1 つだけ渡すと自分の設計の点検になる（外装からはみ出す部品，板厚と曲げ R のそろい，加工品の数）．
出力は <out>/compare.md と compare.json．--views を付けると同じ向き・同じ倍率で並べた図も出す（swkit.views.compare）．

  外形と質量    見えている部品の外形寸法（mm），測った部品の質量の合計（kg）
  まとまり      外形の詰まり（部品の体積 / 外形の箱），外装（いちばん大きい加工品）からはみ出す部品，
                板厚と曲げ R の組，材料の種類（少ないほどそろっている）
  構成          構成部品の数（抑制は除く），部品の種類の数，構成部品パターン・ミラーで置いた割合
  加工品        種類の数と個数，加工の種類（板金，旋削，切削），1 部品あたりのフィーチャ，材料
  購入品        種類の数と個数，締結部品（ねじ・ナット・座金）の数，片方にだけある購入品
  加工品の一覧  名前，加工，外形，質量，フィーチャ数

購入品は，パスに --purchased のどれかを含む部品か，プロパティ「種類」が購入品の部品とする．
--leaf に挙げた文字列を含むアセンブリ（基板など）は中をたどらず 1 点に数える．
SOLIDWORKS を操作するほかのスクリプトと同時に走らせない．開いていなかった文書は閉じる．
"""
from __future__ import annotations

import argparse
import json
import os
import re
from collections import Counter
from pathlib import Path

from .views import Camera, busy

# 締結部品とみなす名前（品番の頭か日本語の名前）
FASTENER = re.compile(r"(^|_)(CB|CBE|CBS|SCB|SCBS|PSET|HCDG|SLW|PWF|SPW|WSS|LBNR|NUT|BOLT)[A-Z]*\d|ボルト|ナット|座金|ねじ|ネジ|ワッシャ|止めねじ|スペーサ", re.I)
SHEET = {"SheetMetal", "SMBaseFlange", "EdgeFlange", "SketchBend", "FlatPattern", "SM3dBend", "OneBend"}
TURN = {"Revolution", "RevCut", "RevolutionThin"}


def _prop(doc, name):
    """構成側を先に，なければファイル側のプロパティを読む．"""
    for cfg in (doc.ConfigurationManager.ActiveConfiguration.Name, ""):
        try:
            mgr = doc.Extension.CustomPropertyManager(cfg)
            v = mgr.Get(name)
            if v:
                return str(v)
        except Exception:
            pass
    return ""


def _process(doc):
    """部品の加工の種類（板金，旋削，切削）とフィーチャの数．"""
    types, f = [], doc.FirstFeature
    while f is not None:
        types.append(f.GetTypeName2)
        f = f.GetNextFeature
    solid = [t for t in types if t in ("Extrusion", "Revolution", "SMBaseFlange", "Sweep", "Blend", "Boss", "BaseBody",
                                       "Thicken", "RevolutionThin", "Imported", "SheetMetal")]
    if any(t in SHEET for t in types):
        kind = "板金"
    elif solid and solid[0] in TURN:
        kind = "旋削"
    elif solid:
        kind = "切削"
    else:
        kind = "その他"
    shape = [t for t in types if t not in ("CommentsFolder", "FavoriteFolder", "HistoryFolder", "SelectionSetFolder",
                                           "SensorFolder", "DocsFolder", "DetailCabinet", "SurfaceBodyFolder",
                                           "SolidBodyFolder", "EnvFolder", "InkMarkupFolder", "EqnFolder", "MaterialFolder",
                                           "RefPlane", "OriginProfileFeature", "ProfileFeature", "RefAxis", "MateGroup",
                                           "AmbientLight", "DirectionLight", "CutListFolder", "SubWeldFolder",
                                           "LiveSectionFolder", "MarkupCommentFolder", "BlockFolder", "NotesAreaFtrFolder",
                                           "ProfileFtrFolder", "SpotLight", "PointLight", "Attribute", "ConfigBuilderFeature",
                                           "DisplayStateFolder", "GridFeature", "BurstFolder", "RefAxisFolder",
                                           "FlatPattern", "SheetMetal", "TemplateSheetMetal", "TemplateFlatPattern",
                                           "UiBend", "ProfileFeature", "SketchBlockDef")]
    return kind, len(shape)


def _sheet(doc):
    """板金の板厚と曲げ R（mm）．板金でなければ None．"""
    f = doc.FirstFeature
    while f is not None:
        if f.GetTypeName2 == "SheetMetal":
            try:
                d = f.GetDefinition
                return round(d.Thickness * 1000, 2), round(d.BendRadius * 1000, 2)
            except Exception:
                return None
        f = f.GetNextFeature
    return None


def _equations(doc):
    try:
        eq = doc.GetEquationMgr
        return [eq.Equation(i) for i in range(eq.GetCount)]
    except Exception:
        return []


def _contents(doc):
    """部品の中身: フィーチャの種類の数，穴ウィザードの名前，関係式，プロパティ（部品番号・種類）．"""
    types, holes, f = Counter(), [], doc.FirstFeature
    sketches, on_face, edges = 0, 0, Counter()
    while f is not None:
        t = f.GetTypeName2
        types[t] += 1
        if t == "HoleWzd":
            holes.append(f.Name)
        elif t == "ProfileFeature":                     # スケッチを置いた所（基準平面か，形状の面か）
            sketches += 1
            try:
                ps = [q.GetTypeName2 for q in (f.GetParents or ())]
                on_face += bool(ps) and "RefPlane" not in ps
            except Exception:
                pass
        elif t in ("Chamfer", "Fillet"):                # 面取り・フィレットの大きさ（C0.5，R3 など）
            try:
                d = f.GetFirstDisplayDimension.GetDimension2(0).SystemValue * 1000
                edges[f"{'C' if t == 'Chamfer' else 'R'}{d:g}"] += 1
            except Exception:
                pass
        f = f.GetNextFeature
    eqs = _equations(doc)
    props = {k: _prop(doc, k) for k in ("PartNo", "品番", "部品番号", "種類", "材質", "加工方法")}
    return {"types": dict(types), "holes": holes, "equations": eqs, "props": {k: v for k, v in props.items() if v},
            "sketches": sketches, "on_face": on_face, "edges": dict(edges)}


def _stamp(p):
    try:
        st = os.stat(p)
        return f"{p}|{st.st_size}|{int(st.st_mtime)}"
    except OSError:
        return None


def _file_info(md, buy, is_asm):
    """部品ファイル 1 つ分の値（同じファイルの構成部品で共通）．"""
    info = {}
    try:
        mp = md.Extension.CreateMassProperty
        info["mass"], info["volume"] = round(mp.Mass, 4), mp.Volume * 1e9   # kg, mm³
        info["density"] = round(mp.Density)                                 # kg/m³（材料が未指定なら 1000）
    except Exception:
        pass
    if not buy and not is_asm:
        info["process"], info["features"] = _process(md)
        try:                                            # 「材料DB|材料名|…」の材料名
            mid = md.MaterialIdName or ""
            info["material"] = mid.split("|")[1] if "|" in mid else mid
        except Exception:
            info["material"] = ""
        try:
            bb = md.GetPartBox(True)
            info["size"] = sorted((round(abs(bb[i + 3] - bb[i]) * 1000) for i in range(3)), reverse=True)
        except Exception:
            info["size"] = []
        info["sheet"] = _sheet(md)
        info.update(_contents(md))
    return info


def load_cache(path):
    """measure の控え（部品ファイルの印 -> 値）を読む．無ければ空．"""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_cache(path, cache):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")


def measure(cam, path, hide=(), purchased=("00_既製品",), leaf=(), cache=None):
    """アセンブリを測る．

    cache: 部品ファイルの印（パス・大きさ・更新時刻）-> 値 の辞書．同じファイルの構成部品は 1 回だけ読み，
    印の変わっていないファイルは前回の値を使う（load_cache / save_cache で生成をまたいで持つ）．
    """
    cache = {} if cache is None else cache
    with busy(cam.app):
        return _measure(cam, path, hide, purchased, leaf, cache)


def _measure(cam, path, hide, purchased, leaf, cache):
    doc, was_open = cam._open(path)
    root = doc.GetActiveConfiguration.GetRootComponent3(True)
    items, patterned, total = [], 0, 0
    asm_eqs = {Path(path).stem: _equations(doc)}       # アセンブリの関係式（トップと中のサブアセンブリ）
    lo, hi = [1e9] * 3, [-1e9] * 3
    pk = tuple(k.lower() for k in purchased)
    files = {str(path)}                                 # 開いたファイル（サブアセンブリを含む）．控えの有効判定に使う

    def file_of(c, p, is_asm):
        """ファイルごとの値（控えにあればそれ）．"""
        key = _stamp(p) or p
        hit = cache.get(key)
        if hit is not None:
            return hit
        md = c.GetModelDoc2
        buy = any(k in p.lower() for k in pk) or (md is not None and _prop(md, "種類") == "購入品")
        hit = {"buy": buy}
        if md is not None:
            if is_asm:
                hit["equations"] = _equations(md)
            hit.update(_file_info(md, buy, is_asm))
        cache[key] = hit
        return hit

    def walk(comp, prefix=""):
        nonlocal patterned, total, lo, hi
        for c in comp.GetChildren or ():
            if c.GetSuppression2 == 0 or any(c.Name2.startswith(h) for h in hide):
                continue
            p = c.GetPathName or ""
            files.add(p)
            is_asm = p.lower().endswith(".sldasm")
            fi = file_of(c, p, is_asm)
            buy = fi["buy"]
            if is_asm and not buy and not any(k in p for k in leaf):
                asm_eqs[Path(p).stem] = fi.get("equations", [])
                walk(c, prefix + c.Name2 + "/")
                continue
            total += 1
            b = c.GetBox(False, False) if c.Visible else None
            if b:
                lo = [min(lo[i], b[i]) for i in range(3)]
                hi = [max(hi[i], b[i + 3]) for i in range(3)]
            item = {"name": Path(p).stem, "kind": "購入品" if buy else "加工品", "asm": is_asm, "path": p, "comp": c.Name2,
                    "box": [round(x * 1000, 1) for x in b] if b else None}
            try:
                item["pattern"] = bool(c.IsPatternInstance) or bool(c.IsMirrored)
                patterned += item["pattern"]
                item["fixed"] = bool(c.IsFixed)
                item["constrained"] = c.GetConstrainedStatus                 # 3 = 完全拘束
            except Exception:
                pass
            item.update({k: v for k, v in fi.items() if k not in ("buy", "equations")})
            items.append(item)
    walk(root)
    mass = sum(i.get("mass") or 0 for i in items)             # 測った部品だけの合計（隠した部品は入らない）
    if not was_open:
        cam.app.CloseDoc(doc.GetTitle)
    size = sorted((round((hi[i] - lo[i]) * 1000) for i in range(3)), reverse=True) if hi[0] > lo[0] else []
    return {"path": str(path), "size": size, "mass": mass, "total": total, "patterned": patterned, "items": items,
            "asm_equations": asm_eqs, "files": sorted(f for f in files if f)}


def outside(m, tol=2.0, shell=None):
    """外装の外形の箱から tol mm 以上はみ出す部品．(外装, [部品])．
    外装は名前の頭 shell で選ぶ．省くといちばん大きい加工品．外装に収める設計では，はみ出すのはつなぐ相手（軸，コネクタ）だけになる．"""
    made = [i for i in m["items"] if i["kind"] == "加工品" and i.get("box")]
    if shell:
        made = [i for i in made if i["name"].startswith(shell)]
    if not made:
        return None, []
    vol = lambda b: (b[3] - b[0]) * (b[4] - b[1]) * (b[5] - b[2])
    shell = max(made, key=lambda i: vol(i["box"]))
    s = shell["box"]
    out = [i for i in m["items"] if i is not shell and i.get("box")
           and any(i["box"][k] < s[k] - tol or i["box"][k + 3] > s[k + 3] + tol for k in range(3))]
    return shell, out


def summary(m):
    """測った結果から比べる数を出す．"""
    made = [i for i in m["items"] if i["kind"] == "加工品"]
    buy = [i for i in m["items"] if i["kind"] == "購入品"]
    fast = [i for i in buy if FASTENER.search(i["name"])]
    proc = Counter(i.get("process", "組") for i in {i["name"]: i for i in made}.values())
    feats = [i["features"] for i in {i["name"]: i for i in made}.values() if "features" in i]
    nomat = {i["name"] for i in made if not i["asm"] and i.get("material") in ("", "未指定") and "外形" not in i["name"]}
    vol = sum(i.get("volume") or 0 for i in m["items"])
    box = 1
    for d in m["size"]:
        box *= d
    shell, out = outside(m)
    sheets = sorted({tuple(i["sheet"]) for i in made if i.get("sheet")})
    mats = {i.get("material") for i in made if i.get("material") and i.get("material") != "未指定"}
    return {
        "外形 mm": " × ".join(map(str, m["size"])),
        "質量 kg": (f"{m['mass']:.2f}" if m["mass"] else "")
                   + (f"（材料が未指定の加工品 {len(nomat)} は密度 1000 kg/m³ の値．比べられない）" if nomat else ""),
        "構成部品の数": m["total"],
        "パターン・ミラーで置いた割合": f"{100 * m['patterned'] / max(1, m['total']):.0f} %",
        "加工品 種類 / 個数": f"{len({i['name'] for i in made})} / {len(made)}",
        "加工の内訳（種類）": "，".join(f"{k} {v}" for k, v in proc.most_common()),
        "加工品 1 部品あたりのフィーチャ": f"{sum(feats) / len(feats):.1f}" if feats else "",
        "購入品 種類 / 個数": f"{len({i['name'] for i in buy})} / {len(buy)}",
        "締結部品 種類 / 個数": f"{len({i['name'] for i in fast})} / {len(fast)}",
        "加工品の割合（個数）": f"{100 * len(made) / max(1, m['total']):.0f} %",
        "外形の詰まり（部品の体積 / 外形の箱）": f"{100 * vol / box:.0f} %" if box else "",
        "外装からはみ出す部品": f"{len(out)}（外装 {shell['name']}）" if shell else "",
        "板厚 / 曲げ R の組": "，".join(f"t{t:g}/R{r:g}" for t, r in sheets) or "なし",
        "材料の種類": len(mats),
    }


def report(ms, labels, out):
    """compare.md と compare.json を書く．"""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    sums = [summary(m) for m in ms]
    lines = ["# 設計の比較", "", "| 項目 | " + " | ".join(labels) + " |", "|---|" + "---|" * len(labels)]
    for k in sums[0]:
        lines.append(f"| {k} | " + " | ".join(str(s[k]) for s in sums) + " |")
    buys = [{i["name"] for i in m["items"] if i["kind"] == "購入品"} for m in ms]
    if len(ms) == 2:
        for k, (a, b) in enumerate(((0, 1), (1, 0))):
            only = sorted(buys[a] - buys[b])
            lines += ["", f"## {labels[a]} にだけある購入品（{len(only)}）", "", "，".join(only) or "なし"]
    for label, m in zip(labels, ms):
        shell, sticking = outside(m)
        if shell:
            names = Counter(i["name"] for i in sticking)
            lines += ["", f"## {label} で外装（{shell['name']}）からはみ出す部品（{len(sticking)}）", "",
                      "，".join(f"{n} × {k}" if k > 1 else n for n, k in names.most_common()) or "なし"]
    for label, m in zip(labels, ms):
        made = {i["name"]: i for i in m["items"] if i["kind"] == "加工品" and not i["asm"]}
        count = Counter(i["name"] for i in m["items"])
        lines += ["", f"## {label} の加工品（{len(made)} 種類）", "", "| 名前 | 個数 | 加工 | 外形 mm | 質量 kg | フィーチャ | 材料 | 板厚 / 曲げ R |",
                  "|---|---|---|---|---|---|---|---|"]
        for n, i in sorted(made.items(), key=lambda kv: -(kv[1].get("mass") or 0)):
            lines.append(f"| {n} | {count[n]} | {i.get('process', '')} | {' × '.join(map(str, i.get('size', [])))} | "
                         f"{i.get('mass') if i.get('mass') is not None else ''} | {i.get('features', '')} | {i.get('material', '')} | "
                         f"{'t{:g} / R{:g}'.format(*i['sheet']) if i.get('sheet') else ''} |")
    (out / "compare.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out / "compare.json").write_text(json.dumps({"labels": labels, "models": ms}, ensure_ascii=False, indent=1), encoding="utf-8")
    return out / "compare.md"


def main():
    ap = argparse.ArgumentParser(description="2 つの設計を同じ物差しで測って比べる（読み取り専用）")
    ap.add_argument("models", nargs="+", help="測るアセンブリ（1 つなら自分の設計の点検，2 つなら比べる）")
    ap.add_argument("--labels", default="", help="表の列の名前（カンマ区切り．省くとファイル名）")
    ap.add_argument("--out", default="compare")
    ap.add_argument("--hide", default="", help="測らない構成部品の名前の頭（カンマ区切り．両方に効く）")
    ap.add_argument("--purchased", default="00_既製品", help="購入品とみなすパスの文字列（カンマ区切り）")
    ap.add_argument("--leaf", default="", help="中をたどらないアセンブリのパスの文字列（カンマ区切り．基板など）")
    ap.add_argument("--views", default="", help="並べた図を出す向き（tri,front など）")
    a = ap.parse_args()
    split = lambda s: [x for x in s.split(",") if x]
    labels, cam = split(a.labels)[:len(a.models)], Camera()
    labels += [Path(p).stem for p in a.models[len(labels):]]
    ms = [measure(cam, Path(p).resolve(), split(a.hide), split(a.purchased), split(a.leaf)) for p in a.models]
    print(report(ms, labels, a.out).read_text(encoding="utf-8"))
    if a.views and len(a.models) == 2:
        from .views import compare
        compare(cam, [(lab, Path(p).resolve(), split(a.hide)) for lab, p in zip(labels, a.models)], split(a.views), a.out, "図")


if __name__ == "__main__":
    main()
