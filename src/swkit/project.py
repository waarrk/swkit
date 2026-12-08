"""設計プロジェクトの共通処理。特定の製品に依らない。

使い方: Project を継承し、部品を作る関数（Part を作って finish で保存）と、アセンブリへ置く関数
（place / ring_of / insert + mate）を書く。寸法は params モジュールの大文字の値を式で参照する。
このクラスが受け持つのは、材料・プロパティの設定と保存、配置した部品の質量集計、
トップアセンブリから見た構成部品の取得、干渉・拘束状態・画像・STEP の出力。
"""
from __future__ import annotations

import ast
import functools
import hashlib
import inspect
import json
import math
import re
import shutil
import time
from pathlib import Path

from .core import SW, Asm, M, Part, Profile, call0, timed

# キャッシュのキーに入れない core.py の部分。形を決めないもの（画像・断面・書き出し、SOLIDWORKS への接続と見張り）を直しても、
# 部品とユニットを作り直さない。部品のキーにはアセンブリの操作（Asm）も入れない
OUTPUT_ONLY = {"image", "edges", "export", "section", "mass", "title", "planes_of", "set_props", "add_config"}
NOT_SHAPE = {"DialogWatch", "Profile", "SW", "commit_free_mb", "process_memory_mb", "timed", "span", "report"}


def shape_source(kit, part=True):
    """形を決める swkit のソース（core.py の該当部分と vendor.py）。part=True なら Asm も除く（部品のキャッシュ用）。"""
    import ast
    text = (kit / "core.py").read_text(encoding="utf-8")
    skip = NOT_SHAPE | ({"Asm"} if part else set())
    out = []
    lines = ast._splitlines_no_ff(text) if hasattr(ast, "_splitlines_no_ff") else None

    def seg(node):
        """ast.get_source_segment と同じ文字列（ファイルを行に分けるのは 1 回だけ．関数ごとに分けると 2 秒かかる）．"""
        if lines is None:
            return ast.get_source_segment(text, node) or ""
        a, b = node.lineno - 1, node.end_lineno - 1
        if a == b:
            return lines[a].encode()[node.col_offset:node.end_col_offset].decode()
        return "".join([lines[a].encode()[node.col_offset:].decode(), *lines[a + 1:b], lines[b].encode()[:node.end_col_offset].decode()])
    for node in ast.parse(text).body:
        name = getattr(node, "name", None)
        if name in skip:
            continue
        if isinstance(node, ast.ClassDef):
            out.append(f"class {node.name}")
            out += [seg(it) for it in node.body
                    if not (isinstance(it, (ast.FunctionDef, ast.AsyncFunctionDef)) and it.name in OUTPUT_ONLY)]
        else:
            out.append(seg(node))
    return chr(10).join(out) + (kit / "vendor.py").read_text(encoding="utf-8")

I3 = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
FLIP_X = ((-1, 0, 0), (0, 1, 0), (0, 0, -1))        # Y 軸まわり 180°
X_DOWN = ((0, -1, 0), (1, 0, 0), (0, 0, 1))         # 部品の X 軸を下へ（上から入れるボルト）
X_TO_NEG_Z = ((0, 0, -1), (0, 1, 0), (1, 0, 0))     # 部品の X 軸をアセンブリの −Z へ
X_TO_Z = ((0, 0, 1), (0, 1, 0), (-1, 0, 0))         # 部品の X 軸をアセンブリの Z 軸へ
X_TO_Y = ((0, 1, 0), (1, 0, 0), (0, 0, -1))         # 部品の X 軸を上へ、Y 軸を前へ
X_TO_Z_Y_TO_X = ((0, 0, 1), (1, 0, 0), (0, 1, 0))   # 部品の X 軸を Z へ、Y 軸を X へ、Z 軸を上へ

GREY, BLACK, YELLOW, BLUE, ORANGE = (0.75, 0.77, 0.8), (0.12, 0.12, 0.13), (0.95, 0.8, 0.1), (0.2, 0.45, 0.85), (0.9, 0.45, 0.1)


def _called_source(obj, fn):
    """fn から self.xxx( で呼ぶ設計側のメソッド（Project に無いもの，部品を作るメソッドを除く）のソースを，呼ぶ順にたどってつなぐ．"""
    seen, out = set(), []

    def add(f):
        for n in re.findall(r"self\.(\w+)", inspect.getsource(f)):         # 呼び出しと、引数に渡すメソッド（kit(path, self.x)）
            m = getattr(type(obj), n, None)
            if m is None or n in seen or hasattr(Project, n) or hasattr(m, "__wrapped__"):
                continue
            seen.add(n)
            m = getattr(m, "__func__", m)
            if not callable(m):
                continue
            try:
                out.append(inspect.getsource(m))
            except (OSError, TypeError):
                continue
            add(m)
    add(fn)
    return "".join(out)


class _Pending:
    """まだ作っていないサブアセンブリ（使い回せないと分かってから作る）．"""
    doc = None

    def __init__(self, path):
        self.path = Path(path)


def _byref():
    import pythoncom
    import win32com.client as wc
    return wc.VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)


def _py_names(code, P):
    """ソースの中で，文字列の式ではなく Python の値として使った設計変数（P.N の個数，if の条件，数値の計算）．"""
    import io
    import tokenize
    kept = []
    try:
        for tok in tokenize.generate_tokens(io.StringIO(code).readline):
            if tok.type != tokenize.STRING:
                kept.append(tok.string)
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return set(re.findall(r"[A-Z][A-Z0-9_]{2,}", code))
    text = " ".join(kept)
    return {n for n in re.findall(r"P\s*\.\s*([A-Z][A-Z0-9_]*)", text) if hasattr(P, n)}


def _changed(ent, deps, P):
    """控えたときから値の変わった設計変数．"""
    out = {n for n in set(deps) | set(ent["deps"]) if ent["deps"].get(n) != deps.get(n)}
    out |= {k for k, v in ent["globals"].items() if repr(getattr(P, k, None)) != v}
    return out


def cached_part(fn):
    """部品を作るメソッドに付ける。作り方と、使った設計変数の値が前回と同じなら、保存済みのファイルを使い回す。

    キャッシュのキーは「メソッドのソース＋swkit のソース＋引数＋その部品が参照した設計変数の値」。
    アセンブリの穴フィーチャが後から部品へ反映されても影響しないよう、保存直後の部品を
    <cad_root>/../.swkit_cache/ に控えておき、使い回すときはそこからコピーする。
    """
    @functools.wraps(fn)
    def wrapper(self, *args):
        key = f"{fn.__name__}{args!r}"
        self._calls.append(key)                          # 組（kit）が中で使った部品を控えるため
        if key in self._done:                            # 同じ生成の中で 2 回目以降は、1 回目の結果をそのまま返す
            return self._done[key]                       # （開いているファイルへ控えを上書きしない）
        # 作り方のソース: メソッドと，そこから呼ぶ設計側のメソッド（経路の計算など）．呼んだ先の設計変数もキーに入れる
        code = inspect.getsource(fn) + _called_source(self, fn)
        props = repr(sorted(self.prop_defaults.items())) if self.prop_defaults else ""   # 既定値を変えたら部品を作り直す
        props += repr(sorted(getattr(self.P, "SHARED", ()) or ()))     # 関係式でつなぐ名前を変えたら作り直す
        src = hashlib.sha1((code + self._kit_src + props).encode("utf-8")).hexdigest()
        ent = self._cache.get(key)
        # メソッドのソースに出てくる設計変数（式の中の名前と P.NAME の両方）の現在値
        names = sorted(n for n in set(re.findall(r"[A-Z][A-Z0-9_]{2,}", code)) if hasattr(self.P, n))
        deps = {n: repr(getattr(self.P, n)) for n in names}
        if ent and ent["src"] == src and ent.get("dims") is not None and self._rewrite_part(key, ent, deps):
            return self._done[key]
        if ent and ent["src"] == src and ent["deps"] == deps and all(repr(getattr(self.P, k, None)) == v for k, v in ent["globals"].items()):
            keep = self._cache_dir / ent["file"]
            dst = self.cad_root / ent["rel"]
            if keep.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                ks = keep.stat()
                same = dst.exists() and dst.stat().st_size == ks.st_size and int(dst.stat().st_mtime) == int(ks.st_mtime)
                if not same:                             # 同じ中身なら写さない（開いているファイルへは写せない。速くもなる）
                    self._free(dst)
                    shutil.copy2(keep, dst)
                self.parts[dst.stem] = (dst, ent["mass"], ent["volume"], tuple(ent["cg"]))
                print(f"  部品 {dst.stem:<22} {ent['mass'] * 1000:8.1f} g  （変更なし。保存済みを使用）")
                self._done[key] = dst.stem
                return dst.stem
        t0 = time.time()
        self._last = None
        self._last_rec = None
        name = fn(self, *args)
        path, m, v, cg = self.parts[name]
        keep = f"{hashlib.sha1(key.encode('utf-8')).hexdigest()[:12]}_{path.name}"
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, self._cache_dir / keep)
        self._cache[key] = {"src": src, "deps": deps, "globals": {k: repr(v) for k, v in (self._last or {}).items()}, "file": keep, "rel": str(path.relative_to(self.cad_root)),
                            "mass": m, "volume": v, "cg": list(cg), "seconds": round(time.time() - t0, 1)}
        if self._last_rec is not None:                   # 値だけを変えたときに書き換える寸法と，書き換えでは済まない設計変数
            self._cache[key]["dims"] = self._last_rec["dims"]
            self._cache[key]["loose"] = sorted(set(self._last_rec["loose"]) | _py_names(code, self.P))
        (self._cache_dir / "index.json").write_text(json.dumps(self._cache, ensure_ascii=False, indent=1), encoding="utf-8")
        self._done[key] = name
        return name
    return wrapper


class Project:
    def __init__(self, params, cad_root, labels=None, use_cache=True):
        """params: 設計パラメータのモジュール。cad_root: 生成する CAD のルート。labels: 基準平面の式 -> 名前。

        use_cache=False なら、保存済みの部品を使い回さずに全部を作り直す（作った部品は控えに残す）。
        """
        self.P = params
        self._run_text = self._run_sources()   # 入力のソースは最初に読む（SOLIDWORKS の起動を待つ間に書き換えられても，読み込んだ版で判定する）
        self.cad_root = Path(cad_root)
        self.labels = dict(labels or {})
        self._cache_dir = self.cad_root.parent / ".swkit_cache"
        idx = self._cache_dir / "index.json"
        self._cache = json.loads(idx.read_text(encoding="utf-8")) if idx.exists() and use_cache else {}
        self._use_cache = use_cache
        self._warm = False             # 前回の生成の終わりの文書を開いたまま使っている
        self._held = set()             # この生成で開いた・作ったアセンブリ（途中で閉じない）
        self._sw = None                # SOLIDWORKS への接続（最初に使うときにつなぐ）
        self.parts = {}        # 名前 -> (path, 質量, 体積, 重心)
        self.instances = []    # 配置した部品 1 個ずつの質量・体積・重心（トップアセンブリ座標）
        self.comp = {}         # (ユニット, 部品名) -> [構成部品名]
        self.kits = {}         # 組の名前 -> 中の部品の控え（組の原点を基準）
        self.warned = []
        self._tree = None
        self._last = None
        self._calls = []       # 呼ばれた部品のキー（cached_part）の順
        self._done = {}        # この生成で作った・使い回した部品（キー → 名前）
        self._t0 = time.time()
        kit = Path(__file__).parent
        # 部品の形を決めるのは core.py の形を作る部分と vendor.py。画像・書き出し・project.py（手順・出力）を直しても作り直さない
        self._kit_src = shape_source(kit, part=True)
        self._unit_src = shape_source(kit, part=False)
        # 出力の設定。断面は重い（大きなアセンブリでは書き出しが止まったように長くなる）ので切らない設定にできる
        self.sections = True          # 全体の図で断面を切って書き出す
        self.export_step = True       # トップアセンブリを STEP で書き出す
        # --quick: 図と STEP を出さない（形を直しては確かめる繰り返しの間．図は次の通常の生成でまとめて出る）
        import sys
        self.quick = "--quick" in sys.argv
        self.skip_inner = ()          # 中どうしの干渉を集計から外すサブアセンブリ（構成部品名の頭，例 "駆動装置-"）
        # 全部品に入れるプロパティの既定値．社内の図枠・部品表の欄に合わせる（例 {"種類": "加工品", "表面処理": "無"}）．
        # finish の引数で部品ごとに上書きできる．"$材質"・"$質量" は SOLIDWORKS の値へのリンクになる
        self.prop_defaults = {}
        # 部品番号を自動で付ける頭（例 "A21-SA03"）．finish で PartNo を渡さない加工品に <頭>-P01 から順に付ける
        self.part_no_prefix = ""
        self._part_no = self._cache.setdefault("part_no", {})   # 品名 -> 部品番号．控えに残し，作り直しても番号を変えない
        # 生成の最後に swkit.review で監査する（開いている文書をそのまま測るので速い）．{ユニット名: 外装の部品名}
        self.review = True
        self.rewritten = set()          # 寸法の書き換えで済ませた部品
        self._kinfo = {}                # 構成のキーと値（_key_of）
        self._rebuilt_holes = False     # 共締め穴の相手のユニットを作り直したか
        self._last_rec = None
        self.review_shell = {}
        self._restored = set()       # 控えから戻したユニット（保存し直さない。ファイルの印を変えないため）
        self._top_path = None
        self._top_key_now = ""

    @property
    def sw(self):
        """SOLIDWORKS への接続．最初に使うときにつなぐ（入力が前回と同じで何もしない生成では，つなぐ時間もかけない）．"""
        if self._sw is None:
            self._sw = SW(self.P, close_root=self.cad_root, keep_open=self._warm_ok)
        return self._sw

    def restore(self):
        """生成中に変えた SOLIDWORKS の設定を戻す（つないでいなければ何もしない）．生成スクリプトの最後に呼ぶ．"""
        if self._sw is not None:
            self._sw.restore()

    # ------------------------------------------------------------ 文書
    def new_part(self):
        """新しい部品を作り，Part を返す．"""
        return self.sw.new_part()

    def new_asm(self, path):
        """新しいアセンブリを作って path に保存し，Asm を返す．"""
        a = self.sw.new_asm()
        a.labels = dict(self.labels)
        self._free(path)
        a.save_as(path)
        self._hold(path)
        return a

    @timed("部品の仕上げ（材料・プロパティ）")
    def finish(self, part: Part, path, mat, color=GREY, transparency=0.0, mass=None, **props):
        """材料・色・プロパティを設定して保存する。

        mat は name / rho / sw（SOLIDWORKS 材料名、無ければ空）を持つもの。
        mass を与えると見かけ密度で質量を合わせる（購入品の外形モデル用）。
        """
        path = Path(path)
        if getattr(mat, "sw", ""):
            part.set_material(mat.sw)
        elif mat.rho:
            part.set_density(mat.rho)
        part.solve_equations()                           # 強制再構築はしない（材料・密度の設定には要らない）
        if mass is not None:
            part.set_density(mass / part.mass()[1])
        part.set_color(color, transparency)
        # 部品テンプレートが構成固有の欄（品番・種類・表面処理など）を持つなら，同じ名前の値はその欄へ書く
        part.solve_equations()
        self._last_rec = {"dims": part.dim_record(), "loose": sorted(part.loose)}
        prefix = props.pop("part_no_prefix", self.part_no_prefix)
        if prefix and "PartNo" not in props and not self.prop_defaults.get("PartNo"):
            props["PartNo"] = self._part_no.setdefault(path.stem, f"{prefix}-P{sum(1 for v in self._part_no.values() if v.startswith(prefix + '-P')) + 1:02d}")
        part.set_props({"品名": path.stem, "材質": mat.name, **self.prop_defaults, **props})
        try:                                             # 非表示で作った文書には表示の操作が効かない
            part.doc.ShowNamedView2("", 7)
            M(part.doc, "ViewZoomtofit2")
        except Exception:
            pass
        self._free(path)
        part.save_as(path)
        m, v, cg = part.mass()
        self.parts[path.stem] = (path, m, v, cg)
        # この部品が参照した設計変数と値（キャッシュの有効判定に使う）
        self._last = {k: getattr(self.P, k) for k in sorted(part.globals)}
        if part.warnings:
            self.warned.append((path.stem, list(part.warnings)))
        now = time.time()
        print(f"  部品 {path.stem:<22} {m * 1000:8.1f} g  {v * 1e6:8.1f} cm3  警告 {len(part.warnings)}  {now - self._t0:5.0f} 秒")
        self._t0 = now
        return path.stem

    def _warm_ok(self, app):
        """SOLIDWORKS に開いている cad/ の文書が，すべて前回うまくいった生成の終わりのままなら True（閉じずに使う）．

        開くのに時間のかかる大きなアセンブリを，生成のたびに閉じて開き直さない．共締め穴のある設計は対象外
        （穴を反映した部品を毎回穴の無い控えに戻すため，開いたままにできない）．
        """
        run = self._cache.get("run") or {}
        if not self._use_cache or not run or run.get("holes", True):
            return False
        files = {k.lower(): v for k, v in (run.get("files") or {}).items()}
        top = run.get("top") or {}
        files[str(top.get("rel", "")).lower()] = top.get("stamp")
        opened = run.get("open") or {}
        if run.get("pid") != call0(app, "GetProcessID"):
            opened = {}
        root = str(self.cad_root.resolve()).lower() + "\\"
        n = 0
        for d in call0(app, "GetDocuments") or ():
            try:
                p = Path(call0(d, "GetPathName") or "?").resolve()
                upd = call0(d, "GetUpdateStamp")
            except Exception:
                continue
            if not str(p).lower().startswith(root):
                continue
            n += 1
            rel = str(p)[len(root):].lower()
            # 生成のあとで画面から直した文書（更新番号が変わる）と，ファイルを置き換えた文書は使わない．
            # 保存の印（GetSaveFlag）は見ない．部品はアセンブリで再構築されるだけで，中身が同じでも立つ
            if opened.get(rel) != upd or not p.exists() or files.get(rel) != self._stamp(p):
                return False
        if n:
            print(f"  開いている文書 {n} 件は前回の生成のまま。閉じずに使う")
        self._warm = True
        return True

    def _update_stamps(self):
        """cad/ の下の開いている文書の更新番号（次の生成で，開いたまま使えるかの判定に使う）．"""
        root = str(self.cad_root.resolve()).lower() + "\\"
        out = {}
        for d in call0(self.sw.app, "GetDocuments") or ():
            try:
                p = str(Path(call0(d, "GetPathName") or "?").resolve())
                if p.lower().startswith(root):
                    out[p[len(root):].lower()] = call0(d, "GetUpdateStamp")
            except Exception:
                pass
        return out

    def _hold(self, path):
        self._held.add(str(Path(path).resolve()).lower())

    @timed("文書を閉じる")
    def _free(self, path):
        """path が SOLIDWORKS に読み込まれたまま（前回の生成から開いたまま）なら，写す・保存する前に閉じる．

        この生成で開いた・作ったアセンブリと，まだ保存していない新しい文書は残し，ほかの cad/ の文書を閉じる．
        前回の生成から開いたままの文書は，起動時に更新番号で中身が変わっていないことを確かめてある（保存せずに閉じてよい）．
        """
        app = self.sw.app
        if app.GetOpenDocumentByName(str(path)) is None:
            return
        root = str(self.cad_root.resolve()).lower()
        for _ in range(4):                               # 参照元のアセンブリを先に閉じ，残った部品を次の周で閉じる
            docs = []
            for d in call0(app, "GetDocuments") or ():
                try:
                    p = str(Path(call0(d, "GetPathName") or "?").resolve()).lower()
                    if p.startswith(root) and p not in self._held:
                        docs.append((call0(d, "GetType"), call0(d, "GetTitle")))
                except Exception:
                    pass
            if not docs:
                break
            for _, title in sorted(docs, reverse=True):
                app.CloseDoc(title)
        if app.GetOpenDocumentByName(str(path)) is not None:
            raise RuntimeError(f"{path} が SOLIDWORKS に読み込まれたままで置き換えられない（この生成で開いたアセンブリが使っている）。"
                               "SOLIDWORKS の文書を閉じてもう一度実行する")

    def _as_last_run(self, path):
        """cad/ のファイルが，前回うまくいった生成の終わりの状態のままか．"""
        files = (self._cache.get("run") or {}).get("files") or {}
        try:
            rel = str(Path(path).relative_to(self.cad_root))
        except ValueError:
            return False
        return Path(path).exists() and files.get(rel) == self._stamp(path)

    def _rewrite_file(self, path, record):
        """ファイルを開いて寸法を書き換え，保存して閉じる．(理由 or None, 質量 kg, 体積 m³, 重心 mm)．"""
        doc = self.sw.open(path)
        part = Part(self.sw, doc, self.P)
        why = part.rewrite(record)
        mass = None
        if why is None:
            part.save()
            mass = part.mass()
        else:
            self.sw.app.CloseDoc(call0(doc, "GetTitle"))
        return why, mass

    def _rewrite_part(self, key, ent, deps):
        """作り方が同じで値だけが変わった部品を，控えのファイルの寸法を書き換えて済ませる．済ませたら True．"""
        changed = _changed(ent, deps, self.P)
        if not changed or not self._use_cache:
            return False
        dimnames = {n for r in ent["dims"] for n in re.findall(r"[A-Z][A-Z0-9_]*", r["expr"])}
        rest = changed - dimnames | (changed & set(ent.get("loose", ())))
        keep = self._cache_dir / ent["file"]
        dst = self.cad_root / ent["rel"]
        if rest or not keep.exists():
            if rest:
                print(f"  部品 {dst.stem:<22} 作り直す（寸法の書き換えで済まない値: {'，'.join(sorted(rest))}）")
            return False
        t0 = time.time()
        ks = keep.stat()
        if not (dst.exists() and dst.stat().st_size == ks.st_size and int(dst.stat().st_mtime) == int(ks.st_mtime)):
            self._free(dst)
            try:                                         # 穴の無い控えを写して書き換える（共締め穴はトップで開け直す）
                shutil.copy2(keep, dst)
            except OSError:
                return False
        why, mass = self._rewrite_file(dst, ent["dims"])
        if why is None:
            shutil.copy2(dst, keep)
        if why is not None:
            print(f"  部品 {dst.stem:<22} 作り直す（{why}）")
            return False
        m, v, cg = mass
        ent.update({"deps": deps, "globals": {k: repr(getattr(self.P, k, None)) for k in ent["globals"]},
                    "mass": m, "volume": v, "cg": list(cg)})
        (self._cache_dir / "index.json").write_text(json.dumps(self._cache, ensure_ascii=False, indent=1), encoding="utf-8")
        self.parts[dst.stem] = (dst, m, v, tuple(cg))
        self._done[key] = dst.stem
        self.rewritten.add(dst.stem)
        print(f"  部品 {dst.stem:<22} {m * 1000:8.1f} g  （寸法だけ書き換え: {'，'.join(sorted(changed))}  {time.time() - t0:.1f} 秒）")
        return True

    def vendor(self, src, dst, rows, origin, mat, mass, color=ORANGE, axis=False, **props):
        """メーカー配布の 3D データを取り込み、原点と向きをそろえて既製品の部品として保存する。

        rows / origin は配布データの座標系で見た、そろえたあとの軸の向きと原点（swkit.vendor.align）。
        axis=True なら X 軸に基準軸を作る（アセンブリでスケッチの線に一致させる相手）。
        """
        from . import vendor
        doc = timed("メーカーデータの取り込み")(vendor.load)(self.sw, src)
        timed("メーカーデータの向きそろえ")(vendor.align)(doc, rows, origin)
        part = Part(self.sw, doc, self.P)
        if axis:
            part.axis_x()
        return self.finish(part, dst, mat, color, mass=mass, 出典=Path(src).name, **props)

    def existing(self, path, rho=None):
        """既にある部品ファイル（RAPiD Design で取り込んだ MISUMI 品など）を、作り直さずに既製品として登録する。

        形状には手を加えない。rho を与えると密度だけ設定して保存する（配布モデルは材料が未設定のことがある）。
        """
        path = Path(path)
        if not path.exists():
            raise FileNotFoundError(f"{path} が無い。swkit.rapid で取り込んでおく")
        part = Part(self.sw, self.sw.open(path), self.P)
        if rho:
            # 密度は 1 回だけ設定する。毎回保存するとファイルの更新時刻が変わり、ユニットの使い回しが効かなくなる
            pm = M(part.ext, "CustomPropertyManager", "")
            if (M(pm, "Get", "swkit_密度") or "") != f"{rho:g}":
                part.set_density(rho)
                part.set_prop("swkit_密度", f"{rho:g}")
                part.save()
        m, v, cg = part.mass()
        self.parts[path.stem] = (path, m, v, cg)
        return path.stem

    # ------------------------------------------------------------ 配置
    def kit(self, path, fn, title=None):
        """組になった部品をサブアセンブリにまとめ、部品と同じ名前で置けるようにする。名前（ファイル名）を返す。

        fn(asm) が組の中を組み立てる（組の原点を基準に、place などで置く）。返った名前は place / group_of / follow_of に渡せる。
        同じ組を何個も使うとき、親のツリーには組が個数分だけ並び、中身は 1 か所を直せば全部に反映される。
        配置の控え（質量・重心・部品表の数量）は、組を置くたびに中の部品へ展開して残す。
        """
        path = Path(path)
        # 組立のソース・設計変数・中の部品の控えが前回と同じで、組のファイルがあれば、組み立て直さずに使う
        code = inspect.getsource(fn)
        names = sorted(n for n in set(re.findall(r"[A-Z][A-Z0-9_]{2,}", code)) if hasattr(self.P, n))
        deps = {n: repr(getattr(self.P, n)) for n in names}
        src = hashlib.sha1((code + self._unit_src + (title or "")).encode("utf-8")).hexdigest()
        ckey = f"kit:{path.relative_to(self.cad_root) if path.is_relative_to(self.cad_root) else path.name}"
        ent = self._cache.get(ckey) if self._use_cache else None
        if ent and ent["src"] == src and ent["deps"] == deps and path.exists():
            for pk in ent["parts"]:                      # 中の部品を呼んで最新にし（使い回しならコピーだけ）、控えの印を比べる
                name = pk.split("(", 1)[0]
                getattr(self, name)(*ast.literal_eval(pk[len(name):]))
            if all(self._part_sig(pk) == sig for pk, sig in ent["parts"].items()):
                inner = ent["inner"]
                for i in inner:
                    i["cg"] = tuple(i["cg"])
                self.parts[path.stem] = (path, ent["mass"], ent["volume"], tuple(ent["cg"]))
                self.kits[path.stem] = inner
                print(f"  組   {path.stem:<22} {ent['mass'] * 1000:8.1f} g  部品 {len(inner)} 個（変更なし。保存済みを使用）")
                return path.stem
        c0 = len(self._calls)
        asm = self.new_asm(path)
        n0, comp0 = len(self.instances), {k: len(v) for k, v in self.comp.items()}
        fn(asm)
        asm.rebuild()
        asm.set_prop("品名", title or path.stem)
        asm.save()
        free = asm.unconstrained()
        if free:
            raise RuntimeError(f"{path.stem}: 拘束されていない構成部品 {free}")
        if asm.warnings:
            self.warned.append((path.stem, list(asm.warnings)))
        inner, self.instances = self.instances[n0:], self.instances[:n0]       # 組の中の控えは、組の原点を基準にした値として持つ
        for k in list(self.comp):                                              # 組の中の構成部品名は親から見た名前ではないので控えない
            self.comp[k] = self.comp[k][:comp0.get(k, 0)]
            if not self.comp[k]:
                del self.comp[k]
        m = sum(i["mass"] for i in inner)
        cg = tuple(sum(i["mass"] * i["cg"][k] for i in inner) / m for k in range(3)) if m else (0.0, 0.0, 0.0)
        self.parts[path.stem] = (path, m, sum(i["volume"] for i in inner), cg)
        self.kits[path.stem] = inner
        used = dict.fromkeys(self._calls[c0:])
        if all(k in self._cache for k in used):
            self._cache[ckey] = {"src": src, "deps": deps, "parts": {k: self._part_sig(k) for k in used}, "inner": inner,
                                 "mass": m, "volume": self.parts[path.stem][2], "cg": list(cg)}
            (self._cache_dir / "index.json").write_text(json.dumps(self._cache, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"  組   {path.stem:<22} {m * 1000:8.1f} g  部品 {len(inner)} 個")
        return path.stem

    def _part_sig(self, key):
        """部品の控えの印（作り方・設計変数・保存したファイル）。組の使い回しの判定に使う。"""
        e = self._cache.get(key) or {}
        return hashlib.sha1(json.dumps([e.get("src"), e.get("deps"), e.get("globals"), e.get("file")], sort_keys=True).encode("utf-8")).hexdigest()

    def record(self, name, rows, t, unit, comp=None):
        """配置した 1 個の質量・体積・重心を控える。t は数値 mm。組（kit）は中の部品に展開して控える。"""
        if name in self.kits:
            for i in self.kits[name]:
                world = tuple(sum(i["cg"][a] * rows[a][k] for a in range(3)) + t[k] for k in range(3))
                self.instances.append({"unit": unit, "part": i["part"], "mass": i["mass"], "volume": i["volume"], "cg": world})
            if comp is not None:
                self.comp.setdefault((unit, name), []).append(comp.Name2)
            return
        _, m, v, cg = self.parts[name]
        world = tuple(sum(cg[i] * rows[i][k] for i in range(3)) + t[k] for k in range(3))
        self.instances.append({"unit": unit, "part": name, "mass": m, "volume": v, "cg": world})
        if comp is not None:
            self.comp.setdefault((unit, name), []).append(comp.Name2)

    def place(self, asm, name, rows=I3, t=(0, 0, 0), unit="", distance=False):
        """軸に平行な姿勢の部品を、アセンブリの基準平面 3 枚に一致させて拘束する。t は式。

        distance=True なら、位置が 0 でない方向は基準平面を作らず、既定の平面からの距離合致で拘束する。
        """
        comp = asm.place(self.parts[name][0], rows, t, distance=distance)
        self.record(name, rows, [asm.val(c) for c in t], unit, comp)
        return comp

    def ring_of(self, asm, name, x, pcd, n, unit, label):
        """X 軸まわりの PCD 上の 1 個を合致で拘束し、構成部品の円形パターンで n 個にする。"""
        seed = self.place(asm, name, t=(x, f"{pcd} / 2", 0), unit=unit)
        asm.circular(seed, n, label)
        r, x0 = asm.val(pcd) / 2, asm.val(x)
        for i in range(1, n):                            # 2 個目以降は X 軸まわりに回した姿勢で控える（重心の向きも回る）
            a = math.radians(360 * i / n)
            c, s = math.cos(a), math.sin(a)
            self.record(name, ((1, 0, 0), (0, c, s), (0, -s, c)), (x0, r * c, r * s), unit)

    def row_of(self, asm, name, t, pitch, n, unit, label, rows=I3):
        """位置 t の 1 個を合致で拘束し、構成部品の直線パターンで X の + 方向へ n 個に並べる。"""
        seed = self.place(asm, name, rows, t, unit=unit)
        if n > 1:
            asm.linear(seed, n, pitch, label)
        t0, dx = [asm.val(c) for c in t], asm.val(pitch)
        for i in range(1, n):
            self.record(name, rows, (t0[0] + i * dx, t0[1], t0[2]), unit)
        return seed

    def group_of(self, asm, items, pitch, n, label, axis="x", distance=False):
        """組になった部品をまとめて，構成部品の直線パターンで軸 axis の + 方向へ n 組に並べる。

        items: 1 組目の部品 [(名前, rows, t, unit)]。t は式。1 組目だけを合致で拘束し，残りはパターンに従わせる。
        アセンブリのツリーには 1 組目とパターン 1 つだけが残り，合致と基準平面は 1 組ぶんで済む。
        """
        seeds = [self.place(asm, name, rows, t, unit=unit, distance=distance) for name, rows, t, unit in items]
        if n > 1:
            asm.linear(seeds, n, pitch, label, axis)
        j, d = "xyz".index(axis), asm.val(pitch)
        for i in range(1, n):
            for name, rows, t, unit in items:
                t0 = [asm.val(c) for c in t]
                t0[j] += i * d
                self.record(name, rows, t0, unit)
        return seeds

    def follow_of(self, asm, items, host, feature, label, distance=False):
        """組になった部品を、相手の部品 host のパターン feature に従わせて並べる（パターン駆動構成部品パターン）。

        items: 1 組目の部品 [(名前, rows, t, unit)]。パターンの 1 個目の位置に置く。host は相手の構成部品、
        feature はその部品の中のフィーチャ名（点が複数の穴ウィザード、直線・円形パターン）。
        個数と位置は相手の部品が決めるので、穴を変えるとねじも付いてくる。質量と重心は、増えた構成部品の実際の位置で控える。
        """
        seeds = [self.place(asm, name, rows, t, unit=unit, distance=distance) for name, rows, t, unit in items]
        by_path = {str(Path(self.parts[name][0]).resolve()).lower(): (name, unit) for name, _, _, unit in items}
        at = {(c.GetPathName.lower(), tuple(round(v * 1000, 2) for v in c.Transform2.ArrayData[9:12])) for c in seeds}
        for c in asm.driven(seeds, host, feature, label):
            name, unit = by_path[str(Path(c.GetPathName).resolve()).lower()]
            a = c.Transform2.ArrayData
            here = (c.GetPathName.lower(), tuple(round(v * 1000, 2) for v in a[9:12]))
            if here in at:      # 1 組目を穴フィーチャの 1 点目以外に置くと、増えた部品が 1 組目と同じ位置に重なる
                raise RuntimeError(f"{label}: 増えた部品が同じ位置に重なった {here[1]}。1 組目を {feature} の 1 点目の位置に置く")
            at.add(here)
            self.record(name, (a[0:3], a[3:6], a[6:9]), [v * 1000 for v in a[9:12]], unit)
        return seeds

    def circle_of(self, asm, items, n, label, distance=False):
        """組になった部品をまとめて，構成部品の円形パターンで X 軸まわりに n 組に等配する。

        items: 1 組目の部品 [(名前, rows, t, unit)]。t は式。ボルトと座金，台とねじのように一緒に回るものを渡す。
        """
        seeds = [self.place(asm, name, rows, t, unit=unit, distance=distance) for name, rows, t, unit in items]
        asm.circular(seeds, n, label)
        for i in range(1, n):
            a = math.radians(360 * i / n)
            c, s = math.cos(a), math.sin(a)

            def rot(v):                                  # X 軸まわりに回す
                return (v[0], c * v[1] - s * v[2], s * v[1] + c * v[2])
            for name, rows, t, unit in items:
                self.record(name, tuple(rot(r) for r in rows), rot([asm.val(x) for x in t]), unit)
        return seeds

    def mirror_of(self, asm, comps, plane, label, opposite=(), files=None):
        """置いた構成部品を基準平面 plane で反対側へ写す（構成部品のミラー）。増えた構成部品のリストを返す。

        comps: place などで置いた構成部品のうち，左右で形が同じもの（ねじ・座金・購入品）。同じ部品のまま写す。
        opposite: 左右で形が違う加工品。反対勝手の部品を作り（名前は files，省くと「元の名前_反対」），部品表に別の部品として載せる。
        plane: "front" / "top" / "right"，または asm.ref_plane の戻り値（ユニットの中心の平面など）。
        片側だけを合致で拘束し，反対側はミラーに従わせる。合致と基準平面が半分で済み，片側を直すと反対側も変わる。
        質量と重心は，増えた構成部品の実際の位置で控える。
        """
        def owner(c):
            for (unit, name), names in self.comp.items():
                if c.Name2 in names:
                    return name, unit
            raise RuntimeError(f"{label}: 控えに無い構成部品 {c.Name2}（place などで置いた構成部品を渡す）")
        src = {str(Path(c.GetPathName).resolve()).lower(): owner(c) for c in comps}
        files = list(files) if files is not None else [Path(c.GetPathName).stem + "_反対" for c in opposite]
        opp = {f.lower(): owner(c) for f, c in zip(files, opposite)}
        new = asm.mirror(comps, plane, label, opposite, files)
        for c in new:
            path = Path(c.GetPathName)
            a = c.Transform2.ArrayData
            rows, t = (a[0:3], a[3:6], a[6:9]), [v * 1000 for v in a[9:12]]
            if str(path.resolve()).lower() in src:
                name, unit = src[str(path.resolve()).lower()]
            else:
                if path.stem.lower() not in opp:
                    raise RuntimeError(f"{label}: 反対勝手の部品の名前が想定と違う {path.name}")
                base, unit = opp[path.stem.lower()]
                name = path.stem
                part = Part(self.sw, call0(c, "GetModelDoc2"), self.P)
                _, m0, v0, _ = self.parts[base]
                m, v, cg = part.mass()
                if abs(m - m0) > 1e-6 * max(m0, 1e-9):     # 材料ではなく密度で決めた部品は，密度が引き継がれない
                    part.set_density(m0 / v0)
                    part.save()
                    m, v, cg = part.mass()
                self.parts[name] = (path, m, v, cg)
            self.record(name, rows, t, unit, c)
        return new

    def comps(self, top, unit, name, first_only=False):
        """トップアセンブリから見た構成部品（サブアセンブリ unit の中の部品 name）。

        first_only: 同じ部品ファイルを複数個使っているとき 1 個目だけ返す。アセンブリの穴フィーチャを
        部品へ反映するとき、同じファイルへ同じ穴が重複して入るのを避ける。
        """
        if self._tree is None:
            self._tree = {}
            root = M(top.doc.ConfigurationManager.ActiveConfiguration, "GetRootComponent3", True)

            def walk(c):
                for ch in (call0(c, "GetChildren") or ()):
                    self._tree[ch.Name2] = ch
                    walk(ch)
            walk(root)
        found = [self._tree.get(f"{unit}-1/{n}") for n in self.comp[(unit, name)]]
        if None in found:
            raise RuntimeError(f"構成部品が見つからない: {unit}/{name}")
        return found[:1] if first_only else found

    # ------------------------------------------------------------ アセンブリ先行の手順
    @staticmethod
    def shared_hole(base, w, pts, size, name, targets, depth, from_pos=True):
        """相手部品と共締めする穴の宣言。build() がトップアセンブリの穴フィーチャとして開け、加工部品へ反映する。

        base / w / pts / size / from_pos は Doc.hole と同じ。depth は必ず指定する（貫通も「板厚＋α」で指示する。
        作成後に貫通へ変更すると、部品への反映が作り直されて重複が残る）。
        targets: 穴を開ける部品 [(ユニット名, 部品名)] または [(ユニット名, 部品名, True)]。
                 3 つ目が True なら、同じ部品ファイルを複数個使っていても 1 個目だけを対象にする
                 （全部を対象にすると、同じ穴が同じ部品ファイルへ二重に反映される）。
                 購入品は対象に入れない。購入品は自身の図面どおりの穴を部品側に持たせる。
        """
        return {"base": base, "w": w, "pts": pts, "size": size, "name": name, "targets": targets, "depth": depth, "from_pos": from_pos}

    def build(self, top_path, units, holes=(), layout=None, title=None, out_dir=None, image_dir=None, prefix="asm"):
        """アセンブリから設計する手順をまとめて実行する。

        units : [(ユニット名, 保存フォルダ, そのサブアセンブリを組み立てる関数 fn(asm))]
        holes : shared_hole() の一覧
        layout: トップアセンブリにレイアウトスケッチを描く関数 fn(top)

        速く終わらせるための段取りはここで決める（設計ごとのコードには書かない）。
          - 部品は cached_part で、変更のないものを使い回す
          - 穴フィーチャは 1 つごとに、トップアセンブリに載っている全構成部品の再構築を起こす。
            そこで、穴の対象になるユニットだけを先に載せて穴を開け、残りのユニットはそのあとで載せる
          - 穴を開けている間は、画面とフィーチャツリーの更新を止める
        """
        top_path = Path(top_path)
        t0 = time.time()

        def lap(msg):
            print(f"{msg}  [{time.time() - t0:5.0f} 秒]")
        out_dir = Path(out_dir or self.cad_root)
        # 0. 入力（生成スクリプト・設計値・swkit・cad/ のファイル）が前回うまくいった生成と同じなら、何もしない
        run_key = self._run_key()
        last = self._cache.get("run") or {}
        if self._use_cache and last.get("key") == run_key and last.get("files") == self._snapshot(top_path):
            lap("変更なし（入力が前回の生成と同じ）。作り直さない。作り直すときは --no-cache")
            return None, {}
        if holes and self._warm:                         # 穴を反映した部品は穴の無い控えに戻すので，開いたままにできない
            self.sw.close_under(self.cad_root)
            self._warm = False
        top_key = self._top_key(layout, units)
        self._top_path, self._top_key_now = top_path, top_key
        top_ent = self._cache.get("top") or {}
        reuse_top = self._use_cache and top_ent.get("key") == top_key and top_path.exists()
        tinfo = self._kinfo.get("top", {})
        rewrite_top = None
        if not reuse_top and self._use_cache and top_path.exists() and top_ent.get("skey") == tinfo.get("skey") and "dims" in top_ent:
            changed = {n for n in set(tinfo["vals"]) | set(top_ent["vals"]) if tinfo["vals"].get(n) != top_ent["vals"].get(n)}
            if not changed & set(top_ent.get("loose", ())):
                reuse_top, rewrite_top = True, changed
        lap("1. 準備" + ("（トップアセンブリは保存済みを使う）" if reuse_top else ""))
        subs = {name: _Pending(Path(d) / f"{name}.SLDASM") for name, d, _ in units}   # 組み直すと決まってから作る
        lap("3. 部品とサブアセンブリ")
        hole_units = {t[0] for h in holes for t in h["targets"]}
        for name, _, fn in units:
            lap(f" [{name}]")
            key = self._unit_key(fn)
            if key is not None and self._unit_restore(name, key, subs):
                continue
            if key is not None and self._unit_rewrite(name, fn, subs):
                continue
            if isinstance(subs[name], _Pending):
                subs[name] = self.new_asm(subs[name].path)
            n0, c0 = len(self.instances), len(self._calls)
            if name in hole_units:
                self._rebuilt_holes = True                   # 穴の相手を作り直した．保存済みのトップの穴は開け直す
            fn(subs[name])
            subs[name].rebuild()
            subs[name].set_prop("品名", name)
            subs[name].save()
            if key is not None:
                self._unit_keep(name, key, subs[name], n0)
                info = self._kinfo.get(f"unit:{fn.__name__}", {})
                self._cache[f"unit:{name}"].update({
                    "skey": info.get("skey"), "vals": info.get("vals", {}), "dims": subs[name].dim_record(),
                    "loose": sorted(set(subs[name].loose) | set(info.get("py", ()))),
                    "calls": list(dict.fromkeys(self._calls[c0:]))})
                (self._cache_dir / "index.json").write_text(json.dumps(self._cache, ensure_ascii=False, indent=1), encoding="utf-8")
        if reuse_top:
            # 配置のコードが前回と同じ。保存済みのトップアセンブリを開くと、作り直したユニット・組・部品も同じ名前で載る
            lap("4. トップアセンブリ（保存済みを開く）")
            for name, a in subs.items():
                if name not in self._restored:           # 控えから戻したユニットはディスクの内容のまま（保存すると印が変わり，図の控えが効かない）
                    a.save()
            n0 = len(self.instances)
            self.top_extras(None, reuse=True)                # 組・部品を最新にする（開く前に。開いた部品へは控えを写せない）。配置はしない
            del self.instances[n0:]
            self._hold(top_path)
            top = Asm(self.sw, self.sw.open(top_path), self.P)
            top.path = top_path
            top.labels = dict(self.labels)
            if holes:                                     # 部品は穴の無い控えに戻っている．穴を消し，最後に今の値で開け直す
                self._drop_holes(top, holes)
            why = top.rewrite(top_ent["dims"]) if rewrite_top else None
            if why is not None:
                print(f"  トップアセンブリを作り直す（{why}）")
                self.sw.app.CloseDoc(call0(top.doc, "GetTitle"))
                top = self._new_top(top_path, layout, subs, holes, title, top_key, tinfo, lap)
            else:
                if rewrite_top:
                    lap(f"   寸法だけ書き換え: {'，'.join(sorted(rewrite_top))}")
                    unit_of = {i["part"]: i["unit"] for i in top_ent["instances"]}
                    fresh = self._instances_of(top.doc, skip=set(subs))
                    for i in fresh:
                        i["unit"] = unit_of.get(i["part"], "")
                    top_ent.update({"key": top_key, "vals": tinfo["vals"], "instances": fresh})
                self.instances.extend([dict(i, cg=tuple(i["cg"])) for i in top_ent["instances"]])
                if holes:
                    lap(f"5. 共締め穴 {len(holes)} フィーチャを開け直す")
                    self._cut_holes(top, holes)
                top.update()                              # 変わった所だけ（全部を作り直さない）
                if holes:
                    self._save_hole_parts(top, holes)
                top.save()
        else:
            top = self._new_top(top_path, layout, subs, holes, title, top_key, tinfo, lap)
        self.outputs(top, subs, out_dir, image_dir or self.cad_root, top_path.with_suffix(".STEP"), prefix)
        lap("完了")
        print(chr(10) + "■ 処理別の所要時間（重複なし）")
        prof = Profile.report(time.time() - t0)
        out_dir.joinpath("build_profile.json").write_text(
            json.dumps({"total_seconds": round(time.time() - t0, 1), "by_kind": prof}, ensure_ascii=False, indent=1), encoding="utf-8")
        # うまくいった生成の入力を控える（ファイルの印は保存し終えた今の状態．--no-cache でも次の生成のために控える）
        self._cache["run"] = {"key": run_key, "files": self._snapshot(top_path), "holes": bool(holes),
                              "top": {"rel": str(top_path.resolve().relative_to(self.cad_root.resolve())), "stamp": self._stamp(top_path)},
                              "pid": call0(self.sw.app, "GetProcessID"), "open": self._update_stamps()}
        for k, ent in self._cache.items():
            if k.startswith("unit:") and isinstance(ent, dict):
                for q in ent.get("parts", {}).values():
                    if Path(q["path"]).exists():
                        q["stamp"] = self._stamp(q["path"])
        (self._cache_dir / "index.json").write_text(json.dumps(self._cache, ensure_ascii=False, indent=1), encoding="utf-8")
        return top, subs

    def _cut_holes(self, top, holes, again=False):
        """共締め穴を開ける．again=True なら，前に開けた同じ名前の穴を消してから開け直す．

        穴は加工部品へ反映される．部品を控えから戻すと反映した穴が消えるので，保存済みのトップアセンブリを使うときも毎回開け直す．
        穴の位置と深さの寸法は控えに入れない（毎回今の値で開けるので，書き換えの対象にならない）．
        """
        d0, loose0 = len(top.dims), set(top.loose)
        SW.quiet(top.doc)
        if again:
            self._drop_holes(top, holes)
        for h in holes:
            scope = [c for t in h["targets"] for c in self.comps(top, t[0], t[1], first_only=len(t) > 2 and t[2])]
            top.hole(h["base"], h["w"], h["pts"], h["size"], h["name"], from_pos=h["from_pos"], depth=h["depth"], scope=scope)
        SW.quiet(top.doc, False)
        del top.dims[d0:]
        top.loose = loose0

    def _save_hole_parts(self, top, holes):
        """共締め穴を反映した部品を保存する（トップだけ保存すると，部品のファイルに穴が残らない）．"""
        seen = set()
        for h in holes:
            for t in h["targets"]:
                for c in self.comps(top, t[0], t[1], first_only=len(t) > 2 and t[2]):
                    md = c.GetModelDoc2
                    if md is None or md.GetPathName in seen:
                        continue
                    seen.add(md.GetPathName)
                    e, w = _byref(), _byref()
                    md.Save3(1, e, w)

    @staticmethod
    def _drop_holes(top, holes):
        """前に開けた共締め穴（同じ名前のフィーチャ）を消す．"""
        names = {h["name"] for h in holes}
        f, old = call0(top.doc, "FirstFeature"), []
        while f is not None:
            if f.Name in names:
                old.append(f)
            f = call0(f, "GetNextFeature")
        for f in old:
            top.doc.ClearSelection2(True)
            f.Select2(False, 0)
            M(top.ext, "DeleteSelection2", 1)          # 1 = 取り込んだスケッチも消す
        top.doc.ClearSelection2(True)
        eq = top.eq                                    # 消したスケッチの寸法を指す関係式を消す
        for i in reversed(range(eq.GetCount)):
            m = re.match(r'\s*"([^"]+@[^"]+)"\s*=', eq.Equation(i))
            if m and M(top.doc, "Parameter", m.group(1)) is None:
                M(eq, "Delete", i)
        return len(old)

    def _new_top(self, top_path, layout, subs, holes, title, top_key, tinfo, lap):
        """トップアセンブリを新しく作る（レイアウト，共締め穴，ユニットとほかの配置）．"""
        top = self.new_asm(top_path)
        if layout is not None:
            lap("2. レイアウトスケッチ")
            layout(top)
            top.save()
        first = [name for name in subs if any(name == t[0] for h in holes for t in h["targets"])]
        lap(f"4. トップアセンブリ（穴に関わるユニット: {'、'.join(first) or 'なし'}）")
        for name in first:
            top.place(subs[name].path)
        top.rebuild()
        if holes:
            lap(f"5. 共締め穴 {len(holes)} フィーチャ（アセンブリの穴 → 加工部品へ反映）")
            self._cut_holes(top, holes)
            self._save_hole_parts(top, holes)
        lap("6. トップアセンブリ（残りのユニットと、ユニットに入らない配置）")
        for name in subs:
            if name not in first:
                top.place(subs[name].path)
        n0 = len(self.instances)
        self.top_extras(top, reuse=False)
        top.rebuild()
        top.set_prop("品名", title or top_path.stem)
        top.save()
        self._cache["top"] = {"key": top_key, "instances": self.instances[n0:], "skey": tinfo.get("skey"),   # --no-cache でも控える
                              "vals": tinfo.get("vals", {}), "dims": top.dim_record(),
                              "loose": sorted(set(top.loose) | set(tinfo.get("py", ())))}
        return top

    def top_extras(self, top, reuse=False):
        """ユニットに入らない配置（既存のアセンブリ、組、トップに直接置く部品）。設計ごとに上書きする。

        reuse=True のときは保存済みのトップアセンブリを使うので、配置はせず、組と部品を最新にするだけにする（top は None）。
        """

    # ------------------------------------------------------------ 入力の控え（全体・トップアセンブリの使い回し）
    def _run_sources(self):
        files = [inspect.getsourcefile(type(self)), getattr(self.P, "__file__", None)]
        kit = Path(__file__).parent
        files += [kit / f for f in ("core.py", "project.py", "vendor.py")]
        return "".join(Path(f).read_text(encoding="utf-8") for f in files if f)

    def _run_key(self):
        """生成の入力のキー: 設計側のスクリプト（このクラスのファイル）、設計値、swkit のソース、コマンドの引数。"""
        import sys
        return hashlib.sha1((self._run_text + repr(sorted(sys.argv[1:]))).encode("utf-8")).hexdigest()

    def _snapshot(self, top_path):
        """cad/ のファイルの印（大きさと更新時刻）。トップアセンブリと一時ファイルは除く。"""
        out = {}
        for f in sorted(self.cad_root.rglob("*")):
            if f.is_file() and not f.name.startswith("~$") and f.resolve() != Path(top_path).resolve()                     and f.suffix.lower() in (".sldprt", ".sldasm", ".step", ".stp"):
                st = f.stat()
                out[str(f.relative_to(self.cad_root))] = [st.st_size, int(st.st_mtime)]
        return out

    def _top_key(self, layout, units):
        """トップアセンブリの構成のキー: レイアウトと top_extras（とそこから呼ぶメソッド）のソース、ユニットの名前、
        基準平面の名前、そこに出てくる設計変数の値、swkit のアセンブリの部分。"""
        seen, src = set(), []

        def add(f):
            code = inspect.getsource(f)
            src.append(code)
            # 呼び出し（self.x(...)）だけでなく、引数に渡すメソッド（kit(path, self.x) など）もたどる
            for n in re.findall(r"self\.(\w+)", code):
                m = getattr(type(self), n, None)
                if callable(m) and n not in seen and not hasattr(Project, n):
                    seen.add(n)
                    add(m)
        if layout is not None:
            add(layout)
        add(type(self).top_extras)
        text = "".join(src) + repr([u[0] for u in units]) + repr(sorted(self.labels.items()))
        return self._key_of("top", text)

    def _key_of(self, what, text):
        """ソースと設計変数の値のキー．値を除いた構成のキーと値を self._kinfo[what] に控える（寸法の書き換えに使う）．"""
        names = sorted(n for n in set(re.findall(r"[A-Z][A-Z0-9_]{2,}", text)) if hasattr(self.P, n))
        deps = "".join(f"{n}={getattr(self.P, n)!r};" for n in names)
        base = text + self._unit_src + Path(__file__).read_text(encoding="utf-8")
        self._kinfo[what] = {"skey": hashlib.sha1(base.encode("utf-8")).hexdigest(),
                             "vals": {n: repr(getattr(self.P, n)) for n in names}, "py": sorted(_py_names(text, self.P)),
                             "kit": "self.kit(" in text}
        return hashlib.sha1((text + deps + self._unit_src + Path(__file__).read_text(encoding="utf-8")).encode("utf-8")).hexdigest()

    # ------------------------------------------------------------ ユニットの使い回し
    def _unit_key(self, fn):
        """ユニットの内容を表すキーを返す。キャッシュを使わないときは None。

        キーは「ユニットを組み立てるメソッドと、そこから呼ぶ設計側のメソッド（部品を作るメソッドを含む）のソース＋そこに出てくる
        設計変数の値＋swkit の形を作る部分」。部品の作り方が変わればキーも変わる。部品ファイルの印は _unit_restore で確かめる。
        穴フィーチャが後から部品へ反映されるユニット（共締め穴の対象）は、build() が使い回しから外す。
        """
        seen, src = set(), []

        def add(f):
            code = inspect.getsource(f)
            src.append(code)
            # 呼び出し（self.x(...)）だけでなく、引数に渡すメソッド（kit(path, self.x) など）もたどる
            for n in re.findall(r"self\.(\w+)", code):
                m = getattr(type(self), n, None)
                if callable(m) and n not in seen and not hasattr(Project, n):
                    seen.add(n)
                    add(m)
        add(fn)
        return self._key_of(f"unit:{fn.__name__}", "".join(src))

    @staticmethod
    def _stamp(path):
        st = Path(path).stat()
        return [st.st_size, int(st.st_mtime)]

    def _unit_keep(self, name, key, asm, n0):
        """組み上がったユニットを控える。"""
        keep = f"unit_{hashlib.sha1(name.encode('utf-8')).hexdigest()[:12]}.SLDASM"
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(asm.path, self._cache_dir / keep)
        inst = self.instances[n0:]
        parts = sorted({i["part"] for i in inst})
        self._cache[f"unit:{name}"] = {
            "key": key, "file": keep, "instances": inst,
            "comp": {k[1]: v for k, v in self.comp.items() if k[0] == name},
            "parts": {n: {"path": str(self.parts[n][0]), "stamp": self._stamp(self.parts[n][0]), "mass": self.parts[n][1],
                          "volume": self.parts[n][2], "cg": list(self.parts[n][3])} for n in parts}}
        (self._cache_dir / "index.json").write_text(json.dumps(self._cache, ensure_ascii=False, indent=1), encoding="utf-8")

    def _instances_of(self, doc, unit="", skip=(), known=None):
        """開いているアセンブリの構成部品から，配置した部品の質量・重心を読み直す（寸法を書き換えたあと）．"""
        out = []
        root = doc.GetActiveConfiguration.GetRootComponent3(True)
        for c in root.GetChildren or ():
            if c.GetSuppression2 == 0:
                continue
            stem = Path(c.GetPathName or "").stem
            if stem in skip:
                continue
            a = c.Transform2.ArrayData
            rows = [a[0:3], a[3:6], a[6:9]]
            t = [a[9] * 1000, a[10] * 1000, a[11] * 1000]
            if stem in self.kits:
                inner = [(i["part"], i["mass"], i["volume"], i["cg"]) for i in self.kits[stem]]
            elif stem in self.parts:
                _, m, v, cg = self.parts[stem]
                inner = [(stem, m, v, cg)]
            elif known and stem in known:                # この生成で呼ばなかった部品（取り込んだ既製品など）は控えの値
                q = known[stem]
                inner = [(stem, q["mass"], q["volume"], q["cg"])]
            else:
                continue
            for part, m, v, cg in inner:
                world = tuple(sum(cg[i] * rows[i][k] for i in range(3)) + t[k] for k in range(3))
                out.append({"unit": unit, "part": part, "mass": m, "volume": v, "cg": world})
        return out

    def _unit_rewrite(self, name, fn, subs):
        """構成が同じで値だけが変わったユニットを，控えのファイルの寸法を書き換えて済ませる．済ませたら True．"""
        ent = self._cache.get(f"unit:{name}")
        info = self._kinfo.get(f"unit:{fn.__name__}", {})
        if not ent or "dims" not in ent or ent.get("skey") != info.get("skey") or not (self._cache_dir / ent["file"]).exists():
            return False
        if info.get("kit"):                            # 組（kit）の中の配置は書き換えられない．組み直す
            return False
        changed = {n for n in set(info["vals"]) | set(ent["vals"]) if info["vals"].get(n) != ent["vals"].get(n)}
        rest = changed & set(ent.get("loose", ()))
        if rest:
            print(f"  ユニット {name} を組み直す（寸法の書き換えで済まない値: {'，'.join(sorted(rest))}）")
            return False
        for call in ent["calls"]:                     # 中の部品を先に最新にする（値だけなら寸法の書き換え）
            m = re.fullmatch(r"(\w+)(\(.*\))", call, re.S)
            args = ast.literal_eval(m.group(2))
            getattr(self, m.group(1))(*(args if isinstance(args, tuple) else (args,)))
        path = subs[name].path
        if subs[name].doc is not None:
            self.sw.app.CloseDoc(call0(subs[name].doc, "GetTitle"))
        if not self._as_last_run(path):             # 前回の生成のままなら，そのファイル（共締め穴の参照の相手）を使う
            self._free(path)
            shutil.copy2(self._cache_dir / ent["file"], path)
        self._hold(path)
        asm = Asm(self.sw, self.sw.open(path), self.P)
        asm.path, asm.labels = path, dict(self.labels)
        why = asm.rewrite(ent["dims"])
        if why is not None:
            print(f"  ユニット {name} を組み直す（{why}）")
            self.sw.app.CloseDoc(call0(asm.doc, "GetTitle"))
            subs[name] = _Pending(path)
            return False
        asm.save()
        subs[name] = asm
        self._restored.add(name)
        inst = self._instances_of(asm.doc, name, known=ent["parts"])
        self.instances.extend(inst)
        for part, comps in ent["comp"].items():
            self.comp[(name, part)] = list(comps)
        shutil.copy2(path, self._cache_dir / ent["file"])
        parts = sorted({i["part"] for i in inst} | set(ent["parts"]))
        ent.update({"key": self._unit_key(fn), "vals": info["vals"], "instances": inst,
                    "parts": {**ent["parts"], **{n: {"path": str(self.parts[n][0]), "stamp": self._stamp(self.parts[n][0]),
                                                      "mass": self.parts[n][1], "volume": self.parts[n][2], "cg": list(self.parts[n][3])}
                                                  for n in parts if n in self.parts}}})
        (self._cache_dir / "index.json").write_text(json.dumps(self._cache, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"  ユニット {name}: 寸法だけ書き換え（{'，'.join(sorted(changed)) or '中の部品だけ'}）")
        return True

    def _unit_restore(self, name, key, subs):
        """控えが今の内容と同じなら、保存済みのサブアセンブリに差し替える。差し替えたら True。"""
        ent = self._cache.get(f"unit:{name}")
        if not ent or ent["key"] != key or not (self._cache_dir / ent["file"]).exists():
            return False
        for n, q in ent["parts"].items():            # 使っている部品ファイルが控えたときのままか
            if not Path(q["path"]).exists() or self._stamp(q["path"]) != q["stamp"]:
                return False
        asm = subs[name]
        path = asm.path
        if asm.doc is not None:
            self.sw.app.CloseDoc(call0(asm.doc, "GetTitle"))
        if not self._as_last_run(path):             # 前回の生成のままなら，そのファイル（共締め穴の参照の相手）を使う
            self._free(path)
            shutil.copy2(self._cache_dir / ent["file"], path)
        self._hold(path)
        new = Asm(self.sw, self.sw.open(path), self.P)
        new.path = path
        new.labels = dict(self.labels)
        subs[name] = new
        self._restored.add(name)
        for n, q in ent["parts"].items():
            self.parts[n] = (Path(q["path"]), q["mass"], q["volume"], tuple(q["cg"]))
        self.instances.extend(ent["instances"])
        for part, comps in ent["comp"].items():
            self.comp[(name, part)] = list(comps)
        print(f"  ユニット {name}: 変更なし。保存済みのサブアセンブリを使用（構成部品 {len(ent['instances'])} 個）")
        return True

    # ------------------------------------------------------------ 出力
    def outputs(self, top, subs, out_dir, image_dir, step_path, prefix):
        """拘束状態・干渉・質量・画像・STEP を出力する。subs: {名前: Asm}。"""
        out_dir, image_dir = Path(out_dir), Path(image_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        image_dir.mkdir(parents=True, exist_ok=True)
        free = {}
        for name, a in list(subs.items()) + [("トップアセンブリ", top)]:
            if a.warnings:
                self.warned.append((name, list(a.warnings)))
            free[name] = a.unconstrained()
            print(f"   {name}: 拘束されていない構成部品 {free[name] or 'なし'}")
        (out_dir / "cad_mass.json").write_text(json.dumps(self.instances, ensure_ascii=False, indent=1), encoding="utf-8")
        (out_dir / "cad_warnings.json").write_text(
            json.dumps({"warnings": self.warned, "unconstrained": free}, ensure_ascii=False, indent=1), encoding="utf-8")
        geo = self._geo_key()
        ent = self._cache.get("out:干渉") or {}
        if self._use_cache and ent.get("key") == geo and (out_dir / "cad_interference.json").exists():
            inter = json.loads((out_dir / "cad_interference.json").read_text(encoding="utf-8"))
            print(f"干渉: 形が前回と同じ。前回の集計を使う（{len(inter)} 件）")
            self._report_inter(inter)
        else:
            inter = self._interference(top, out_dir)
            self._cache["out:干渉"] = {"key": geo}
        self._top_images(top, image_dir, prefix)
        top.doc.ShowNamedView2("", 7)
        M(top.doc, "ViewZoomtofit2")
        if self.export_step and not self.quick:
            top.export(step_path)
        else:
            print("  STEP は書き出さない（書き出すときは export_step を真にする）")
        top.save()
        if self.review:
            self._review(subs, out_dir)
        m, v, cg = top.mass()
        print(f"全体 質量 {m:.2f} kg, 実体体積 {v * 1e3:.2f} L, 重心 {tuple(round(c, 1) for c in cg)}")
        print("警告のあった文書:", [w[0] for w in self.warned] or "なし")

    def _review(self, subs, out_dir):
        """ユニットごとに swkit.review の規則で監査し，out_dir/review/ に書く．否があっても止めない．"""
        from . import review
        from .compare import _stamp, load_cache, measure, save_cache
        from .views import Camera
        t0 = time.time()
        cam = Camera.__new__(Camera)                  # 画面の設定を変えずに，開いている SOLIDWORKS をそのまま使う
        cam.app = self.sw.app
        cpath = self._cache_dir / "measure.json"
        cache = load_cache(cpath)
        last = cache.setdefault("review:", {})        # ユニット -> {印, 結果}．使ったファイルの印が同じなら測り直さない
        results, labels, fresh = [], [], 0
        for name, a in subs.items():
            path = a.doc.GetPathName
            ent = last.get(name)
            shell = self.review_shell.get(name)
            if ent and ent["shell"] == shell and all(_stamp(f) == st for f, st in ent["stamps"].items()):
                res = ent["result"]
            else:
                try:
                    m = measure(cam, Path(path), cache=cache)
                except Exception as e:                  # 監査は生成を止めない
                    print(f"  監査できない: {name} {e}")
                    continue
                res = review.rules(m, self.cad_root.parent, shell)
                files = {path} | set(m["files"])
                last[name] = {"shell": shell, "stamps": {f: _stamp(f) for f in files}, "result": res}
                fresh += 1
            results.append(res)
            labels.append(name)
        save_cache(cpath, cache)
        print(f"  監査: 測り直したユニット {fresh} / {len(labels)}  {time.time() - t0:.1f} 秒")
        if results:
            path = review.report(results, labels, Path(out_dir) / "review")
            for name, res in zip(labels, results):
                bad = [f"{r[0]}" for r in res if r[2] in (review.NG, review.WARN)]
                print(f"  監査 {name}: 否 {sum(r[2] == review.NG for r in res)}，注意 {sum(r[2] == review.WARN for r in res)} {bad}")
            print(f"  監査の結果: {path}")

    # ------------------------------------------------------------ 出力の控え
    def _geo_key(self, folders=("",)):
        """形のキー: cad/ のファイルの印（folders で始まるものだけ）とトップアセンブリの構成のキー。"""
        snap = self._snapshot(self._top_path or "")
        snap = {k: v for k, v in snap.items() if any(k.replace(chr(92), "/").startswith(f) for f in folders)}
        return hashlib.sha1((json.dumps(snap, sort_keys=True) + self._top_key_now).encode("utf-8")).hexdigest()

    def cached_out(self, group, fn, files, folders=("",), extra=""):
        """図などの出力を控える。見せる部品のファイル（cad/ の下の folders で始まるもの）・トップアセンブリの構成・
        出力する関数のソース・swkit の core.py が前回と同じで、出力のファイル files がそろっていれば、fn を呼ばない。"""
        src = inspect.getsource(fn) + (Path(__file__).parent / "core.py").read_text(encoding="utf-8") + extra
        key = hashlib.sha1((self._geo_key(folders) + src).encode("utf-8")).hexdigest()
        ent = self._cache.get(f"out:{group}") or {}
        if self._use_cache and ent.get("key") == key and all(Path(f).exists() for f in files):
            print(f"  図 {group}: 見せる部品と作り方が前回と同じ。前回の図を使う（{len(files)} 枚）")
            return False
        if self.quick:                                   # 控えのキーは更新しない（次の通常の生成で出す）
            print(f"  図 {group}: --quick なので出さない")
            return False
        fn()
        self._cache[f"out:{group}"] = {"key": key}
        (self._cache_dir / "index.json").write_text(json.dumps(self._cache, ensure_ascii=False, indent=1), encoding="utf-8")
        return True

    @staticmethod
    def _report_inter(inter):
        print(f"干渉 {len(inter)} 件")
        for it in inter:
            print("   ", it)

    def _interference(self, top, out_dir):
        inter = top.interference()
        if self.skip_inner:                              # 手で設計したサブアセンブリの中どうしの干渉は，そちらで確かめるので外す
            inner = lambda n: next((p for p in self.skip_inner if n.startswith(p)), None)   # noqa: E731
            n0 = len(inter)
            inter = [it for it in inter if not (inner(it[0]) and inner(it[0]) == inner(it[1]))]
            print(f"干渉の集計から外した（サブアセンブリの中どうし）: {n0 - len(inter)} 件 {list(self.skip_inner)}")
        (out_dir / "cad_interference.json").write_text(json.dumps(inter, ensure_ascii=False, indent=1), encoding="utf-8")
        self._report_inter(inter)
        return inter

    def _top_images(self, top, image_dir, prefix):
        tags = ["iso", "front", "top", "right"] + (["section", "section_iso"] if self.sections else [])
        self.cached_out("全体", lambda: self._draw_top(top, image_dir, prefix), [image_dir / f"{prefix}_{t}.png" for t in tags],
                        extra=inspect.getsource(Project._draw_top) + repr(self.sections))

    def _draw_top(self, top, image_dir, prefix):
        self.sw.activate(top.doc)
        SW.quiet(top.doc, False)
        try:                                             # 画像には形だけを出す（スケッチ・平面・軸・原点を隠す）
            self.sw.app.FrameState = 1                   # ウィンドウを最大化
            top.ext.SetUserPreferenceToggle(198, 0, True)
        except Exception:
            pass
        for view, tag in ((7, "iso"), (1, "front"), (5, "top"), (4, "right")):
            top.doc.ShowNamedView2("", view)
            M(top.doc, "ViewZoomtofit2")
            top.export(image_dir / f"{prefix}_{tag}.png")
        # 断面: 正面の基準平面で切り、正面と等角から書き出す（被覆や筒の中の構成を図にする）
        if self.sections and top.section("front"):
            for view, tag in ((1, "section"), (7, "section_iso")):
                top.doc.ShowNamedView2("", view)
                M(top.doc, "ViewZoomtofit2")
                top.export(image_dir / f"{prefix}_{tag}.png")
            top.section(on=False)
        try:
            top.ext.SetUserPreferenceToggle(198, 0, False)
        except Exception:
            pass
