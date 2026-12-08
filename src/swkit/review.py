"""設計を規則で監査する（読み取り専用．何も保存しない）．

    python -m swkit.review <アセンブリ> [...] [--root プロジェクトのルート] [--shell 外装の部品名]
                           [--hide 名前,...] [--leaf 文字列,...] [--purchased 00_既製品,...] [--out フォルダ]

規則は，熟練の設計者が手で作ったモデル（38 部品，9 ユニット）の流儀から決めた．判定は「良」「注意」「否」「対象外」．
否が 1 つでもあれば終了コード 1．複数のアセンブリを渡すと，規則ごとに並べた表を出す（設計どうしの比べ方にも使う）．
出力は <out>/review.md と review.json．

  部品  材料，部品番号と種類，稜の処理（面取り・フィレット），関係式，板金の曲げ R，スケッチを置く面，面取りの大きさ
  組立  締結部品，太いねじの座金，旋削の加工品，配線の引き出し，外装からのはみ出し，拘束と固定，参照の場所，位置合わせの長穴，
        アセンブリの関係式
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from .compare import FASTENER, load_cache, measure, outside, save_cache
from .views import Camera

OK, WARN, NG, NA = "良", "注意", "否", "対象外"
WASHER = re.compile(r"PWF|SLW|SPW|WSS|座金|ワッシャ", re.I)
BOLT = re.compile(r"(?:^|_)(?:CBE?|SCB|HBN|BOLT)(\d+)[-_]|M(\d+)\s*x", re.I)
GLAND = re.compile(r"グランド|グロメット|gland|grommet", re.I)
SWITCH = re.compile(r"スイッチ|D2SW|SHL-|SW\b|switch", re.I)
# 寸法の関係式で，名前と数字（2 倍・半分と，角度の 90・180・360 を除く）が混ざったもの．"D1@ｽｹｯﾁ1" = "A" + 1 など
MIXED = re.compile(r'^\s*"[^"]*@[^"]*"\s*=\s*(?=.*"[^"]+")(?=.*(?<![\w.])(?!(?:2|90|180|360)(?![\d.]))\d+(?:\.\d+)?(?![\w.])).*$')


def stand_in(i):
    """基板やハーネスの代わりに置いた外形だけの部品（加工しない）．"""
    return bool(re.search(r"外形|基板|Board|PCB", i["name"], re.I)) or "Sweep" in i.get("types", {})


def _made(m):
    """加工品（部品）．同じ部品は 1 つにまとめる．外形だけの部品は除く．"""
    return list({i["name"]: i for i in m["items"] if i["kind"] == "加工品" and not i["asm"] and "types" in i
                 and not stand_in(i)}.values())


def _names(items, k=8):
    names = sorted({i["name"] for i in items})
    return "，".join(names[:k]) + (f" ほか {len(names) - k}" if len(names) > k else "")


def rules(m, root=None, shell=None):
    """規則ごとの判定 [(番号, 観点, 判定, 内容)]．"""
    made, items = _made(m), m["items"]
    buy = [i for i in items if i["kind"] == "購入品"]
    out = []

    def add(no, what, level, detail):
        out.append((no, what, level, detail))

    # ---------------------------------------------------------------- 部品
    # SOLIDWORKS の材料か，密度を設定して材質の欄を埋めたもの（ライブラリに無い材料）なら割り当て済み
    bad = [i for i in made if (not i.get("material") or i["material"] == "未指定")
           and not (i.get("props", {}).get("材質") and i.get("density") not in (None, 1000))]
    add("P1", "加工品に材料を割り当てる（質量と見積りが正しくなる）", NA if not made else NG if bad else OK,
        f"未指定 {len(bad)} / {len(made)}：{_names(bad)}" if bad else f"{len(made)} 部品すべて" if made else "加工品なし")
    bad = [i for i in made if not any(k in i.get("props", {}) for k in ("PartNo", "品番", "部品番号")) or "種類" not in i.get("props", {})]
    add("P2", "部品番号と手配の種類をプロパティに入れる", NA if not made else WARN if bad else OK,
        f"欠け {len(bad)} / {len(made)}：{_names(bad)}" if bad else "すべて")
    cut = [i for i in made if i.get("process") in ("切削", "旋削") and min(i.get("size") or [99]) > 3]   # 薄板は除く
    bad = [i for i in cut if not (i["types"].get("Chamfer", 0) + i["types"].get("Fillet", 0))]
    add("P3", "削る部品の稜に面取りかフィレットを入れる", NA if not cut else WARN if bad else OK,
        f"無し {len(bad)} / {len(cut)}：{_names(bad)}" if bad else f"{len(cut)} 部品")
    mixed = [(i, [e for e in i.get("equations", []) if MIXED.match(e)]) for i in made]
    mixed = [(i, e) for i, e in mixed if e]
    many = [i for i in made if len(i.get("equations", [])) > 15]
    add("P4", "関係式は共有する値だけにし，数字の混ざった式を作らない",
        NG if mixed else WARN if many else OK,
        (f"数字の混ざった式 {sum(len(e) for _, e in mixed)} 本（{_names([i for i, _ in mixed])}，例 {mixed[0][1][0]}）" if mixed else "")
        + (f"　15 本を超える部品 {len(many)}：{_names(many)}" if many else "")
        or f"1 部品あたり {sum(len(i.get('equations', [])) for i in made) / max(1, len(made)):.1f} 本")
    rs = sorted({i["sheet"][1] for i in made if i.get("sheet")})
    add("P5", "板金の曲げ R を板厚によらず 1 種類にそろえる", NA if not rs else WARN if len(rs) > 1 else OK,
        "R " + "，".join(f"{r:g}" for r in rs) if rs else "板金なし")
    # 最初のスケッチ（素材の形）は基準平面でよい．2 つ目からはその加工をする形状の面に置く（手の設計で 8 割，生成で 2 割）
    later = [(i, i.get("sketches", 0) - 1, i.get("on_face", 0)) for i in made if i.get("sketches", 0) > 2]
    n, f = sum(x[1] for x in later), sum(x[2] for x in later)
    low = [i for i, k, o in later if o < k / 2]
    add("P6", "後の加工のスケッチは，その加工をする形状の面に置く", NA if not n else WARN if f < n / 2 else OK,
        f"形状の面 {f} / {n}（{100 * f / n:.0f} %）" + (f"　半分に満たない部品 {len(low)}：{_names(low)}" if low else "") if n else "スケッチが 3 つ以上の部品なし")
    sizes = {}
    for i in made:
        for k, v in i.get("edges", {}).items():
            sizes[k] = sizes.get(k, 0) + v
    big_c = {k: v for k, v in sizes.items() if k.startswith("C") and float(k[1:]) > 2}
    add("P7", "稜は小さな面取り（C0.5〜C1）でそろえ，大きな面取りは形の理由がある所だけにする",
        NA if not sizes else WARN if big_c and sum(big_c.values()) > sum(v for k, v in sizes.items() if k.startswith("C")) / 4 else OK,
        "，".join(f"{k} {v}" for k, v in sorted(sizes.items(), key=lambda kv: -kv[1])) or "なし")

    # ---------------------------------------------------------------- 組立
    holes = sum(len(i.get("holes", [])) for i in made)
    fast = [i for i in buy if FASTENER.search(i["name"])]
    add("A1", "締結部品をモデルに入れる（干渉と部品表で確かめるため）", NG if holes and not fast else OK,
        f"加工品の穴 {holes} に対して締結部品 {len(fast)}")
    big = [i for i in fast if (mm := BOLT.search(i["name"])) and int(mm.group(1) or mm.group(2)) >= 8]
    wash = [i for i in buy if WASHER.search(i["name"])]
    add("A2", "M8 以上のねじは平座金とばね座金の組で締める", NA if not big else WARN if not wash else OK,
        f"M8 以上 {len(big)} 本，座金 {len(wash)} 個" if big else "M8 以上のねじなし")
    turn = [i for i in made if i.get("process") == "旋削"]
    add("A3", "回る・滑る・受ける所は規格品で組む（旋削の加工品は理由を書く）", WARN if turn else OK,
        f"旋削 {len(turn)}：{_names(turn)}" if turn else "旋削の加工品なし")
    gl = [i for i in buy if GLAND.search(i["name"])]
    add("A4", "外との配線はコネクタで切る（グランドで直に引き出さない）", WARN if gl else OK,
        f"グランド・グロメット {len(gl)}：{_names(gl)}" if gl else "なし")
    if shell:
        sh, stick = outside(m, shell=shell)
        stick_made = [i for i in stick if i["kind"] == "加工品"]
        add("A5", "外装に収め，外へ出すのはつなぐ部品（ねじ，軸，コネクタ）だけにする",
            NA if not sh else WARN if stick_made else OK,
            f"外装 {sh['name']} から出る加工品 {len(stick_made)}：{_names(stick_made)}（購入品 {len(stick) - len(stick_made)}）" if sh else f"外装 {shell} が無い")
    else:
        add("A5", "外装に収め，外へ出すのはつなぐ部品だけにする", NA, "--shell で外装を指定すると判定する")
    loose = [i for i in items if i.get("constrained") not in (None, 3) and not i.get("pattern")]
    fixed = [i for i in items if i.get("fixed")]
    add("A6", "構成部品は固定せず，合致で完全に拘束する", NG if loose else WARN if fixed else OK,
        (f"拘束不足 {len(loose)}：{_names(loose)}　" if loose else "") + (f"固定 {len(fixed)}：{_names(fixed)}" if fixed else "") or "すべて完全拘束")
    if root:
        r = str(Path(root).resolve()).lower()
        far = [i for i in items if i.get("path") and not i["path"].lower().startswith(r)]
        add("A7", "部品はプロジェクトの中のファイルから入れる", NG if far else OK,
            f"外 {len(far)}：{_names(far)}" if far else "すべて中")
    else:
        add("A7", "部品はプロジェクトの中のファイルから入れる", NA, "--root で判定する")
    sw = [i for i in items if SWITCH.search(i["name"])]
    slots = sum(1 for i in made for h in i.get("holes", []) if "ｽﾛｯﾄ" in h or "スロット" in h)
    add("A8", "スイッチ・センサの位置は長穴で合わせる（現物合わせの追加工にしない）",
        NA if not sw else WARN if not slots else OK, f"スイッチ・センサ {len(sw)}，長穴 {slots}" if sw else "スイッチ・センサなし")
    ae = m.get("asm_equations", {})
    amix = {k: [e for e in v if MIXED.match(e)] for k, v in ae.items()}
    amix = {k: v for k, v in amix.items() if v}
    many = {k: len(v) for k, v in ae.items() if len(v) > 15}
    add("A9", "アセンブリの関係式は共有する値だけにする（配置の距離は値のまま）",
        NG if amix else WARN if many else OK,
        (f"数字の混ざった式 {sum(len(v) for v in amix.values())} 本（{'，'.join(amix)}）　" if amix else "")
        + ("，".join(f"{k} {n} 本" for k, n in many.items()) if many else "")
        or f"{sum(len(v) for v in ae.values())} 本")
    return out


def report(results, labels, out):
    """review.md と review.json を書く．"""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    lines = ["# 設計の監査", ""]
    if len(results) > 1:
        lines += ["| 番号 | 観点 | " + " | ".join(labels) + " |", "|---|---|" + "---|" * len(labels)]
        for k, (no, what, *_r) in enumerate(results[0]):
            lines.append(f"| {no} | {what} | " + " | ".join(r[k][2] for r in results) + " |")
        lines.append("")
    for label, res in zip(labels, results):
        n = {lv: sum(1 for r in res if r[2] == lv) for lv in (OK, WARN, NG, NA)}
        lines += [f"## {label}（良 {n[OK]}，注意 {n[WARN]}，否 {n[NG]}，対象外 {n[NA]}）", "",
                  "| 番号 | 観点 | 判定 | 内容 |", "|---|---|---|---|"]
        lines += [f"| {no} | {what} | {lv} | {detail} |" for no, what, lv, detail in res]
        lines.append("")
    (out / "review.md").write_text("\n".join(lines), encoding="utf-8")
    (out / "review.json").write_text(json.dumps({"labels": labels, "results": results}, ensure_ascii=False, indent=1), encoding="utf-8")
    return out / "review.md"


def main():
    ap = argparse.ArgumentParser(description="設計を規則で監査する（読み取り専用）")
    ap.add_argument("models", nargs="+", help="アセンブリ")
    ap.add_argument("--labels", default="", help="列の名前（カンマ区切り．省くとファイル名）")
    ap.add_argument("--root", default="", help="プロジェクトのルート（参照の場所を判定する）")
    ap.add_argument("--shell", default="", help="外装の部品名（カンマ区切りでアセンブリごと．外装からのはみ出しを判定する）")
    ap.add_argument("--hide", default="", help="測らない構成部品の名前の頭（カンマ区切り）")
    ap.add_argument("--purchased", default="00_既製品", help="購入品とみなすパスの文字列（カンマ区切り）")
    ap.add_argument("--leaf", default="", help="中をたどらないアセンブリのパスの文字列（基板など）")
    ap.add_argument("--out", default="review")
    ap.add_argument("--cache", default="", help="部品ファイルの値の控え（既定 <out>/measure_cache.json．印の変わらないファイルは読み直さない）")
    a = ap.parse_args()
    split = lambda s: [x for x in s.split(",") if x]
    labels = split(a.labels)[:len(a.models)]
    labels += [Path(p).stem for p in a.models[len(labels):]]
    shells = split(a.shell) + [""] * len(a.models)
    cam = Camera()
    cpath = Path(a.cache or Path(a.out) / "measure_cache.json")
    cache = load_cache(cpath)
    results = []
    for p, sh in zip(a.models, shells):
        m = measure(cam, Path(p).resolve(), split(a.hide), split(a.purchased), split(a.leaf), cache=cache)
        results.append(rules(m, a.root or None, sh or None))
    save_cache(cpath, cache)
    print(report(results, labels, a.out).read_text(encoding="utf-8"))
    sys.exit(1 if any(r[2] == NG for res in results for r in res) else 0)


if __name__ == "__main__":
    main()
