"""人が作ったモデルの作り方を調べる（読み取り専用．何も保存しない）．

    python -m swkit.survey <アセンブリ・部品・図面> [...] [--out フォルダ] [--root プロジェクトのルート]
                           [--skip 文字列,...]

アセンブリから使っている部品をたどり，部品・アセンブリ・図面ごとに次を JSON に書き出し，まとめを survey.md に出す．
設計者の流儀（名前の付け方，スケッチの拘束の付け方，合致の相手，プロパティの欄，図面の様式）を読み取り，
生成するモデルをそれに合わせるために使う．

  名前        フィーチャ・スケッチ・寸法を既定の名前のまま使うか．レイアウトのスケッチや基準平面の名前
  フィーチャ  種類ごとの数（穴ウィザード，面取り，パターン，板金の板厚と曲げ R）
  スケッチ    完全定義の割合，置いた面（既定の平面・作った平面・形状の面），拘束の種類の内訳
  関係式      グローバル変数と関係式を使う部品
  プロパティ  ファイル側と構成側の欄，値の例，空のままの欄
  アセンブリ  固定・抑制した構成部品，合致の種類と相手（面・基準面），パターン，ミラー，コンテキスト内のフィーチャ
  参照        ルートの外（ほかの PC・ダウンロード・一時フォルダ）を指す参照，見つからない参照
  図面        シートフォーマット，図枠の欄，ビュー

抑制した構成部品だけが使う部品は「抑制中」として分けて数える（試しに入れて使わなかった部品が，流儀の集計に混ざらない）．
--skip に挙げた文字列を含むパス（購入品，基板の出力など）は中を調べない．
SOLIDWORKS を操作するほかのスクリプトと同時に走らせない．開いていた文書は閉じない．
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path

import pythoncom
import win32com.client as wc

from .config import PROGID

# SOLIDWORKS の列挙（swconst.tlb で確かめた値）
RELATION = {1: "距離", 2: "角度", 3: "半径", 4: "水平", 5: "鉛直", 6: "正接", 7: "平行", 8: "垂直", 9: "一致", 10: "同心",
            11: "対称", 12: "中点", 13: "交点", 14: "等しい", 15: "直径", 16: "オフセット", 17: "固定", 25: "水平点",
            26: "鉛直点", 27: "同一線上", 28: "同一円弧", 32: "エンティティ変換", 41: "両側の距離", 47: "スケッチのオフセット",
            57: "スケッチのパターン", 76: "直線パターンの数", 77: "円形パターンの数"}
MATE = {0: "一致", 1: "同心", 2: "垂直", 3: "平行", 4: "正接", 5: "距離", 6: "角度", 8: "対称", 11: "幅", 12: "スケッチにロック",
        16: "ロック", 20: "座標系", 21: "スロット", 22: "ヒンジ", 23: "スライダ", 24: "外形中心", 25: "磁気"}
MATE_REF = {0: "点", 1: "線", 2: "円", 3: "平面", 4: "円筒", 5: "球", 6: "セット", 7: "円錐", 11: "楕円", 12: "曲線"}
FEATURE = {"Extrusion": "押し出し", "ICE": "カット押し出し", "Cut": "カット", "HoleWzd": "穴ウィザード", "Fillet": "フィレット",
           "Chamfer": "面取り", "CirPattern": "円形パターン", "LPattern": "直線パターン", "MirrorPattern": "ミラー",
           "Revolution": "回転", "RevCut": "回転カット", "RevolutionThin": "薄板回転", "SMBaseFlange": "ベースフランジ",
           "EdgeFlange": "エッジフランジ", "SketchBend": "スケッチ曲げ", "Sweep": "スイープ", "Shell": "シェル",
           "MirrorStock": "ミラー部品", "Blend": "ロフト", "Thicken": "厚み付け", "Rib": "リブ", "Draft": "抜き勾配"}
ASM_FEATURE = {"ReferencePattern": "パターンの構成部品", "LocalLPattern": "直線パターン", "LocalCirPattern": "円形パターン",
               "DerivedHolePattern": "穴に従うパターン", "DerivedLPattern": "部品のパターンに従う", "DerivedCirPattern": "部品の円形パターンに従う",
               "MirrorCompFeat": "構成部品のミラー", "InContextFeatHolder": "コンテキスト内のフィーチャ", "FtrFolder": "フォルダ",
               "RefPlane": "基準平面", "ProfileFeature": "スケッチ", "RefAxis": "基準軸", "CompositeCurve": "複合カーブ",
               "HoleWzd": "穴ウィザード", "ICE": "カット押し出し"}
# 部品の形に関係しないツリーの項目
TREE_SKIP = {"CommentsFolder", "FavoriteFolder", "HistoryFolder", "SelectionSetFolder", "SensorFolder", "DocsFolder",
             "DetailCabinet", "SurfaceBodyFolder", "SolidBodyFolder", "EnvFolder", "InkMarkupFolder", "EqnFolder",
             "MaterialFolder", "AmbientLight", "DirectionLight", "EditBorderFeature", "CutListFolder", "SubWeldFolder",
             "LiveSectionFolder", "MarkupCommentFolder", "BlockFolder", "NotesAreaFtrFolder", "ProfileFtrFolder",
             "SpotLight", "PointLight", "Attribute", "ConfigBuilderFeature", "DisplayStateFolder", "GridFeature",
             "BurstFolder", "RefAxisFolder", "OriginProfileFeature"}
BOOKKEEPING = {"RefPlane", "ProfileFeature", "3DProfileFeature", "FlatPattern", "SheetMetal", "SMGaugeTableFolder",
               "TemplateSheetMetal", "TemplateFlatPattern", "Reference", "MateGroup", "FtrFolder"}
DEFAULT_PLANES = {"正面", "平面", "右側面", "Front Plane", "Top Plane", "Right Plane", "Front", "Top", "Right"}
# 既定の名前（フィーチャを作ったときに付く名前）．これに当たらない名前は，人が付けた名前とみなす
DEFAULT_NAME = re.compile(
    r"^(ｽｹｯﾁ|スケッチ|3Dｽｹｯﾁ|Sketch|3DSketch|ﾎﾞｽ|ボス|Boss|ｶｯﾄ|カット|Cut|ﾌｨﾚｯﾄ|フィレット|Fillet|面取り|Chamfer|ﾐﾗｰ|ミラー|Mirror|"
    r"円形ﾊﾟﾀｰﾝ|直線ﾊﾟﾀｰﾝ|CirPattern|LPattern|回転|Revolve|平面|Plane|軸|Axis|ﾍﾞｰｽ|ベース|Base|ｴｯｼﾞ|Edge|板金|Sheet|"
    r"ﾌﾗｯﾄ|Flat|ｽｲｰﾌﾟ|Sweep|ﾛﾌﾄ|Loft|ｼｪﾙ|Shell|ﾘﾌﾞ|Rib|抜き勾配|Draft|ﾍﾞﾝﾄﾞ|境界ﾎﾞｯｸｽ|複合ｶｰﾌﾞ|ﾌｫﾙﾀﾞｰ|前後関係|"
    r"構成部品の|参照|M\d|Ø|ϕ|φ|\d)")
DEFAULT_DIM = re.compile(r"D\d+")
HOLE_DIM = re.compile(r"(穴|ねじ|ﾄﾞﾘﾙ|ﾈｼﾞ|座ぐり|皿|Hole|Thread|Drill|Csink|Cbore)")


def _safe(fn, default=None):
    try:
        return fn()
    except Exception:
        return default


def _i4():
    return wc.VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)


def _bstr():
    return wc.VARIANT(pythoncom.VT_BYREF | pythoncom.VT_BSTR, "")


# ---------------------------------------------------------------- 1 文書を読む
def _dims(f):
    out, dd, n = [], _safe(lambda: f.GetFirstDisplayDimension), 0
    while dd is not None and n < 500:
        d = _safe(lambda: dd.GetDimension2(0))
        if d is not None:
            out.append({"name": _safe(lambda: d.Name), "value": _safe(lambda: round(d.SystemValue * 1000, 4))})
        dd, n = _safe(lambda: f.GetNextDisplayDimension(dd)), n + 1
    return out


def _sketch(f):
    sk = _safe(lambda: f.GetSpecificFeature2)
    if sk is None:
        return None
    segs = _safe(lambda: sk.GetSketchSegments) or ()
    kinds, cons, rels = Counter(), 0, Counter()
    for s in segs:
        kinds[str(_safe(lambda: s.GetType, -1))] += 1
        cons += bool(_safe(lambda: s.ConstructionGeometry, False))
    for r in (_safe(lambda: sk.RelationManager.GetRelations(0)) or ()):
        rels[str(_safe(lambda: r.GetRelationType, -1))] += 1
    return {"status": _safe(lambda: sk.GetConstrainedStatus), "segs": dict(kinds), "construction": cons,
            "relations": dict(rels), "parents": [_safe(lambda: p.Name) for p in (_safe(lambda: f.GetParents) or ())]}


def _ref_name(ref):
    n = _safe(lambda: ref.Name)
    if isinstance(n, str):
        return n
    return "面" if _safe(lambda: ref.GetFeature) is not None else None


def _mate(sub):
    m = _safe(lambda: sub.GetSpecificFeature2)
    if m is None:
        return None
    ents = []
    for i in range(_safe(lambda: m.GetMateEntityCount, 0) or 0):
        me = _safe(lambda: m.MateEntity(i))
        if me is not None:
            comp = _safe(lambda: me.ReferenceComponent)
            ents.append({"comp": _safe(lambda: comp.Name2) if comp is not None else None,
                         "kind": _safe(lambda: me.ReferenceType2), "ref": _ref_name(_safe(lambda: me.Reference))})
    return {"type": _safe(lambda: m.Type), "ents": ents}


def _features(doc, asm):
    out, f = [], _safe(lambda: doc.FirstFeature)
    while f is not None:
        t = _safe(lambda: f.GetTypeName2, "?")
        if t not in TREE_SKIP:
            e = {"name": f.Name, "type": t}
            if t in ("ProfileFeature", "3DProfileFeature"):
                e["sketch"] = _sketch(f)
            subs, sub = [], _safe(lambda: f.GetFirstSubFeature)
            while sub is not None:
                st = _safe(lambda: sub.GetTypeName2, "?")
                se = {"name": sub.Name, "type": st}
                if st in ("ProfileFeature", "3DProfileFeature"):
                    se["sketch"] = _sketch(sub)
                    se["dims"] = _dims(sub)
                if asm and t == "MateGroup":
                    se["mate"] = _mate(sub)
                subs.append(se)
                sub = _safe(lambda: sub.GetNextSubFeature)
            if subs:
                e["subs"] = subs
            e["dims"] = _dims(f)
            if t == "SheetMetal":
                d = _safe(lambda: f.GetDefinition)
                e["sheet"] = {"t": _safe(lambda: round(d.Thickness * 1000, 3)), "r": _safe(lambda: round(d.BendRadius * 1000, 3))}
            out.append(e)
        f = _safe(lambda: f.GetNextFeature)
    return out


def _props(doc):
    out = {}
    for cfg in [""] + list(_safe(lambda: doc.GetConfigurationNames) or ()):
        cpm = _safe(lambda: doc.Extension.CustomPropertyManager(cfg))
        d = {}
        for n in (_safe(lambda: cpm.GetNames) or ()):
            v, r = _bstr(), _bstr()
            _safe(lambda: cpm.Get4(n, False, v, r))
            d[n] = [v.value, r.value]
        if d:
            out[cfg or "(ファイル)"] = d
    return out


def read_model(doc, path):
    """部品かアセンブリを 1 つ読む．"""
    asm = Path(path).suffix.upper() == ".SLDASM"
    eq = _safe(lambda: doc.GetEquationMgr)
    d = {"path": str(path), "configs": list(_safe(lambda: doc.GetConfigurationNames) or ()), "props": _props(doc),
         "equations": [_safe(lambda i=i: eq.Equation(i)) for i in range(_safe(lambda: eq.GetCount, 0) or 0)],
         "features": _features(doc, asm)}
    if asm:
        root = _safe(lambda: doc.GetActiveConfiguration.GetRootComponent3(True))
        d["components"] = [{"name": c.Name2, "path": _safe(lambda: c.GetPathName), "fixed": _safe(lambda: c.IsFixed),
                            "suppressed": _safe(lambda: c.GetSuppression2) == 0, "pattern": _safe(lambda: c.IsPatternInstance)}
                           for c in (_safe(lambda: root.GetChildren) or ())]
    else:
        d["material"] = _safe(lambda: doc.MaterialIdName)
        box = _safe(lambda: doc.GetPartBox(True))
        d["box"] = [round(v * 1000, 2) for v in box] if box else None
        d["bodies"] = len(_safe(lambda: doc.GetBodies2(0, True)) or ())
    return d


def read_drawing(doc):
    """図面のシート・ビュー・図枠の欄を読む．"""
    sheets = []
    for sn in _safe(lambda: doc.GetSheetNames, ()) or ():
        doc.ActivateSheet(sn)
        sh = doc.GetCurrentSheet
        views, v = [], _safe(lambda: doc.GetFirstView)
        v = _safe(lambda: v.GetNextView)
        while v is not None:
            views.append({"name": v.Name, "model": Path(_safe(lambda: v.GetReferencedModelName) or "").name,
                          "scale": _safe(lambda: list(v.ScaleRatio)), "config": _safe(lambda: v.ReferencedConfiguration)})
            v = _safe(lambda: v.GetNextView)
        sheets.append({"sheet": sn, "format": _safe(lambda: sh.GetTemplateName), "views": views})
    return {"sheets": sheets, "props": _props(doc)}


# ---------------------------------------------------------------- たどる
class Survey:
    def __init__(self, root, skip=()):
        self.root = Path(root).resolve()
        self.skip = tuple(skip)
        self.app = wc.Dispatch(PROGID)
        self.models, self.drawings = {}, {}
        self.foreign, self.missing, self.moved = set(), set(), {}
        self.active, self.suppressed = set(), set()        # 抑制していない構成部品から使われる文書，抑制した構成部品だけが使う文書
        self._index = None

    def _find(self, p):
        """参照のパスを，このPCのファイルに読み替える．ルートの外や旧い場所を指していれば名前で探す．"""
        if not p:
            return None
        q = Path(p)
        if "\\VC~~\\" in p or "^" in q.name:                  # アセンブリの中に保存した仮想部品（開くと一時フォルダに出る）
            return q if q.exists() else None
        inside = str(q).lower().startswith(str(self.root).lower())
        if not inside:
            self.foreign.add(p)
        if q.exists() and inside:
            return q
        if self._index is None:
            self._index = {}
            for x in self.root.rglob("*"):
                if x.suffix.upper() in (".SLDPRT", ".SLDASM"):
                    self._index.setdefault(x.name.lower(), []).append(x)
        hit = self._index.get(q.name.lower(), [])
        if len(hit) == 1:
            self.moved[p] = str(hit[0])
            return hit[0]
        if q.exists():
            return q
        self.missing.add(p)
        return None

    def _open(self, path, kind):
        doc = self.app.OpenDoc6(str(path), kind, 2 | (1 if kind == 3 else 0), "", _i4(), _i4())   # 読み取り専用
        if doc is None:
            self.missing.add(str(path))
        return doc

    def run(self, targets):
        before = {(_safe(lambda: d.GetPathName) or "").lower() for d in (_safe(lambda: self.app.GetDocuments) or ())}
        try:
            for t in targets:
                t = Path(t).resolve()
                if t.suffix.upper() == ".SLDDRW":
                    doc = self._open(t, 3)
                    if doc is not None:
                        self.drawings[str(t)] = read_drawing(doc)
                    continue
                self._walk(t)
        finally:
            for d in list(_safe(lambda: self.app.GetDocuments) or ()):
                if (_safe(lambda: d.GetPathName) or "").lower() not in before:
                    _safe(lambda: self.app.CloseDoc(d.GetTitle))

    def _walk(self, top):
        kind = 2 if top.suffix.upper() == ".SLDASM" else 1
        doc = self._open(top, kind)
        if doc is None:
            return
        self.active.add(str(top))
        uses = {}                                                # 文書 -> 抑制していない構成部品から使われるか
        if kind == 2:
            _safe(lambda: doc.ResolveAllLightWeightComponents(False))
            for c in (_safe(lambda: doc.GetComponents(False)) or ()):
                q = self._find(_safe(lambda: c.GetPathName))
                if q is None or any(s in str(q) for s in self.skip):
                    continue
                on = _safe(lambda: c.GetSuppression2) != 0
                uses[str(q)] = uses.get(str(q), False) or on
        for p, on in [(str(top), True)] + sorted(uses.items()):
            (self.active if on else self.suppressed).add(p)
            if p in self.models:
                continue
            k = 2 if p.upper().endswith(".SLDASM") else 1
            d = doc if p == str(top) else self._open(p, k)
            if d is not None:
                self.models[p] = read_model(d, p)
        self.suppressed -= self.active

    # ------------------------------------------------------------ まとめ
    def summary(self):
        L = []
        w = L.append
        parts = {p: m for p, m in self.models.items() if p.upper().endswith(".SLDPRT")}
        asms = {p: m for p, m in self.models.items() if p.upper().endswith(".SLDASM")}
        live = {p: m for p, m in parts.items() if p in self.active}
        dead = {p: m for p, m in parts.items() if p in self.suppressed}
        w("# モデルの作り方の調査\n")
        w(f"アセンブリ {len(asms)}，部品 {len(live)}（ほかに抑制した構成部品だけが使う部品 {len(dead)}），図面 {len(self.drawings)}\n")
        w("抑制した構成部品だけが使う部品は，下の集計で「抑制中」として分けた．\n")
        groups = [("使用中", live)] + ([("抑制中", dead)] if dead else [])
        w("## 部品の作り方\n")
        w("| 項目 | " + " | ".join(g for g, _ in groups) + " |")
        w("|---|" + "---|" * len(groups))
        stats = [self._part_stats(g) for _, g in groups]
        for key in stats[0]:
            w(f"| {key} | " + " | ".join(str(s.get(key, "")) for s in stats) + " |")
        w("")
        for (g, ps), s in zip(groups, stats):
            ft = Counter()
            for m in ps.values():
                for f in m["features"]:
                    if f["type"] not in BOOKKEEPING:
                        ft[FEATURE.get(f["type"], f["type"])] += 1
            w(f"フィーチャの種類（{g}）: " + "，".join(f"{k} {v}" for k, v in ft.most_common()) + "\n")
            rel = Counter()
            for m in ps.values():
                for sk in self._sketches(m):
                    for k, v in (sk.get("relations") or {}).items():
                        rel[RELATION.get(int(k), k)] += v
            tot = sum(rel.values()) or 1
            w(f"スケッチの拘束（{g}，割合 %）: " + "，".join(f"{k} {v / tot * 100:.1f}" for k, v in rel.most_common(16)) + "\n")
        sm = [(Path(p).stem, f["sheet"]) for p, m in live.items() for f in m["features"] if f.get("sheet")]
        if sm:
            w("板金（板厚 / 曲げ R）: " + "，".join(f"{n} {s['t']}/{s['r']}" for n, s in sm) + "\n")
        eqp = [Path(p).stem for p, m in live.items() if m["equations"]]
        w(f"関係式を持つ部品: {', '.join(eqp) or 'なし'}\n")
        named = sorted({f["name"] for m in live.values() for f in m["features"]
                        if f["type"] not in BOOKKEEPING and not DEFAULT_NAME.match(f["name"])})
        w(f"人が付けたフィーチャ名（例）: {'，'.join(named[:30]) or 'なし'}\n")
        nomat = [Path(p).stem for p, m in live.items() if not m.get("material") or m["material"].endswith("|未指定") or "未指定" in (m["material"] or "")]
        w(f"材料を割り当てていない部品: {', '.join(nomat) or 'なし'}\n")
        cfgs = Counter(tuple(m["configs"]) for m in live.values())
        w("構成: " + "，".join(f"{'/'.join(k)} {v}" for k, v in cfgs.most_common()) + "\n")
        self._props_md(w, {p: m for p, m in self.models.items() if p in self.active})
        self._asm_md(w, asms)
        self._refs_md(w)
        self._drawings_md(w)
        return "\n".join(L)

    @staticmethod
    def _sketches(m):
        for f in m["features"]:
            for s in [f] + f.get("subs", []):
                sk = s.get("sketch")
                if sk and not (f["type"] == "HoleWzd" and sk.get("segs")):        # 穴ウィザードの断面（自動で作られる）は除く
                    yield sk

    def _part_stats(self, ps):
        n = len(ps) or 1
        feats = [f for m in ps.values() for f in m["features"] if f["type"] not in BOOKKEEPING]
        sks = [sk for m in ps.values() for sk in self._sketches(m)]
        on_default = sum(1 for s in sks if any(p in DEFAULT_PLANES for p in s["parents"]))
        on_plane = sum(1 for s in sks if not any(p in DEFAULT_PLANES for p in s["parents"])
                       and any(p and re.match(r"(平面|Plane)\d", p) for p in s["parents"]))
        dims = [d for m in ps.values() for f in m["features"] for s in [f] + f.get("subs", []) for d in s.get("dims", [])
                if not HOLE_DIM.search(d["name"] or "")]
        planes = sum(max(0, sum(1 for f in m["features"] if f["type"] == "RefPlane") - 3) for m in ps.values())
        t = Counter(f["type"] for f in feats)
        named_dims = sum(1 for d in dims if not DEFAULT_DIM.fullmatch(d["name"] or ""))
        return {
            "部品の数": len(ps),
            "1 部品あたりのフィーチャ": f"{len(feats) / n:.1f}",
            "人が名前を付けたフィーチャ": f"{sum(1 for f in feats if not DEFAULT_NAME.match(f['name'])) / max(1, len(feats)) * 100:.0f} %",
            "名前を付けた寸法（穴ウィザードの寸法を除く）": f"{named_dims / max(1, len(dims)) * 100:.0f} %",
            "完全定義のスケッチ": f"{sum(1 for s in sks if s['status'] == 3) / max(1, len(sks)) * 100:.0f} %",
            "既定の平面に置いたスケッチ": f"{on_default / max(1, len(sks)) * 100:.0f} %",
            "作った基準平面に置いたスケッチ": f"{on_plane / max(1, len(sks)) * 100:.0f} %",
            "形状の面に置いたスケッチ": f"{(len(sks) - on_default - on_plane) / max(1, len(sks)) * 100:.0f} %",
            "1 部品あたりの作った基準平面": f"{planes / n:.1f}",
            "1 部品あたりの穴ウィザード": f"{t['HoleWzd'] / n:.1f}",
            "1 部品あたりの面取り": f"{t['Chamfer'] / n:.1f}",
            "1 部品あたりのフィレット": f"{t['Fillet'] / n:.1f}",
            "1 部品あたりのパターン・ミラー": f"{(t['CirPattern'] + t['LPattern'] + t['MirrorPattern']) / n:.1f}",
            "関係式（1 部品あたり）": f"{sum(len(m['equations']) for m in ps.values()) / n:.1f}",
        }

    @staticmethod
    def _props_md(w, docs):
        w("## プロパティ\n")
        keys, empty, ex = Counter(), Counter(), {}
        for m in docs.values():
            for cfg, d in m["props"].items():
                scope = "ファイル" if cfg == "(ファイル)" else "構成"
                for k, (val, res) in d.items():
                    keys[(scope, k)] += 1
                    if not (res or "").strip():
                        empty[(scope, k)] += 1
                    elif (res or "").strip() not in ("-",):
                        ex.setdefault((scope, k), set()).add(f"{val}" if val.startswith('"SW-') else res)
        w("| 置き場所 | 欄 | 文書の数 | 空の数 | 値の例 |")
        w("|---|---|---|---|---|")
        for (scope, k), c in keys.most_common():
            vals = sorted(ex.get((scope, k), ()))[:4]
            w(f"| {scope} | {k} | {c} | {empty[(scope, k)]} | {' / '.join(v.replace('|', '/') for v in vals)} |")
        w("")

    @staticmethod
    def _asm_md(w, asms):
        w("## アセンブリ\n")
        for p, m in sorted(asms.items()):
            comps = m.get("components", [])
            mates, refs, ft = Counter(), Counter(), Counter()
            for f in m["features"]:
                ft[ASM_FEATURE.get(f["type"], f["type"])] += 1
                for s in f.get("subs", []) if f["type"] == "MateGroup" else ():
                    mt = s.get("mate")
                    if not mt:
                        continue
                    mates[MATE.get(mt["type"], "その他")] += 1
                    for e in mt["ents"]:
                        r = e.get("ref")
                        refs["基準面・基準軸" if r and r != "面" else ("面" if r == "面" else MATE_REF.get(e["kind"], "その他"))] += 1
            w(f"### {Path(p).stem}\n")
            w(f"構成部品 {len(comps)}（固定 {sum(1 for c in comps if c['fixed'])}，抑制 {sum(1 for c in comps if c['suppressed'])}，"
              f"パターン {sum(1 for c in comps if c['pattern'])}）\n")
            w("合致: " + "，".join(f"{k} {v}" for k, v in mates.most_common()) + "\n")
            w("合致の相手: " + "，".join(f"{k} {v}" for k, v in refs.most_common()) + "\n")
            w("ツリー: " + "，".join(f"{k} {v}" for k, v in ft.items() if k not in ("MateGroup", "Reference", "基準平面", "スケッチ")) + "\n")
            planes = [f["name"] for f in m["features"] if f["type"] == "RefPlane"][3:]
            sks = [f["name"] for f in m["features"] if f["type"] in ("ProfileFeature", "3DProfileFeature")]
            folders = [f["name"] for f in m["features"] if f["type"] == "FtrFolder" and "EndTag" not in f["name"]]
            w(f"基準平面: {'，'.join(planes) or 'なし'}／スケッチ: {'，'.join(sks) or 'なし'}／フォルダ: {'，'.join(folders) or 'なし'}\n")

    def _refs_md(self, w):
        w("## 参照\n")
        w(f"ルート（{self.root.name}）の外を指す参照 {len(self.foreign)}，見つからない参照 {len(self.missing)}，"
          f"保存した場所と違う場所で（名前で）見つかった参照 {len(self.moved)}\n")
        w("ルートの外を指す参照は，ほかの PC では開けない．プロジェクトの中のファイルに置き換えて保存し直す．\n")
        for title, items in (("ルートの外", sorted(self.foreign)), ("見つからない", sorted(self.missing)), ("場所が違う", sorted(self.moved))):
            for x in items[:15]:
                w(f"- {title}: `{x}`")
        w("")

    def _drawings_md(self, w):
        if not self.drawings:
            return
        w("## 図面\n")
        for p, d in self.drawings.items():
            fmt = {Path((s["format"] or "").replace("\\", "/")).name for s in d["sheets"]}
            views = sum(len(s["views"]) for s in d["sheets"])
            props = {k: v[1] for cfg in d["props"].values() for k, v in cfg.items() if (v[1] or "").strip()}
            w(f"- {Path(p).name}: シートフォーマット {', '.join(fmt)}，ビュー {views}，図枠の欄 {', '.join(list(props)[:14])}")
        w("")


def main():
    ap = argparse.ArgumentParser(description="人が作ったモデルの作り方を調べる（読み取り専用）")
    ap.add_argument("targets", nargs="+", help="アセンブリ・部品・図面")
    ap.add_argument("--out", default="survey", help="出力のフォルダ（JSON と survey.md）")
    ap.add_argument("--root", default=".", help="プロジェクトのルート．この外を指す参照を数える")
    ap.add_argument("--skip", default="", help="中を調べないパスの文字列（カンマ区切り．購入品・基板の出力など）")
    a = ap.parse_args()
    s = Survey(a.root, [x for x in a.skip.split(",") if x])
    from .views import busy
    with busy(s.app):                                    # 呼び出しを速くする
        s.run(a.targets)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "models.json").write_text(json.dumps({"models": s.models, "drawings": s.drawings, "active": sorted(s.active),
                                                 "suppressed": sorted(s.suppressed), "foreign": sorted(s.foreign),
                                                 "missing": sorted(s.missing), "moved": s.moved},
                                                ensure_ascii=False, indent=1), encoding="utf-8")
    md = s.summary()
    (out / "survey.md").write_text(md, encoding="utf-8")
    print(md)


if __name__ == "__main__":
    main()
