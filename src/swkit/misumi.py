"""MISUMI の商品ページで仕様を絞り込み，型番を決める．決めた型番は RAPiD Design で取り込める（swkit.rapid）．

RAPiD Design の絞り込みの画面は，中に埋め込んだ Chromium（CefSharp，画面外で描いて絵として出す）で MISUMI のカタログを
表示している．画面の部品を外から読めないので，同じカタログを MISUMI のサイトで開いて，Playwright で絞り込む．
ブラウザは swkit.meviy と同じ専用のプロファイルを使う．ログインは人が行う．ID は meviy と同じ MISUMI の ID．

    python -m swkit.misumi search <キーワード>                         商品（シリーズ）の一覧と ID
    python -m swkit.misumi specs <シリーズ ID か URL> [仕様=値 ...]     絞り込みの欄と選べる値，残りの型番の数
    python -m swkit.misumi pick <シリーズ ID か URL> 仕様=値 ... [--import <保存先>]
                                                                       型番を決める．--import で RAPiD から取り込む

値は画面に出る文字のとおりに書く（例: 材質=ステンレス 呼び=12）．選択肢に無い値は，範囲を入れる欄があれば最小・最大に同じ値を入れる
（長さを 1 mm 単位で指定できる商品など）．注文・カートには進まず，ページを読んで絞り込みの選択肢を押すだけ．
"""
from __future__ import annotations

import re
import sys
import time

BASE = "https://jp.misumi-ec.com"
DETAIL = BASE + "/vona2/detail/{}/"

_SPECS_JS = """() => [...document.querySelectorAll('#specPanel div[class*="SpecFrame_frame"]')].map(f => {
    const name = (f.querySelector('[class*="specName"]') || {}).textContent || '';
    const opts = [...f.querySelectorAll('li[role="checkbox"]')].map(li => ({
        text: li.textContent.trim(), checked: li.getAttribute('aria-checked') === 'true',
        disabled: li.getAttribute('aria-disabled') === 'true'}));
    const range = !!f.querySelector('[class*="FilterByRange_wrapper"][data-type="free"]');
    return {name: name.trim(), options: opts, range: range};
})"""


def series_url(s):
    """シリーズの ID（数字）か URL を，商品ページの URL にする．"""
    s = str(s).strip()
    if s.startswith("http"):
        return s
    if re.fullmatch(r"\d{9,}", s):
        return DETAIL.format(s)
    raise ValueError(f"シリーズの ID か URL ではない: {s}")


def _wait_panel(page):
    page.wait_for_selector("#specPanel", timeout=45000)
    page.wait_for_timeout(1500)


def open_series(page, s):
    page.goto(series_url(s), wait_until="domcontentloaded", timeout=60000)
    _wait_panel(page)


def specs(page):
    """絞り込みの欄の一覧 [{name, options: [{text, checked, disabled}], range}]（RoHS の欄を除く）．"""
    return page.evaluate(_SPECS_JS)


def status(page):
    """{'confirmed': 確定したか, 'count': 残りの型番の数, 'part_number': 確定した型番}．"""
    txt = page.inner_text("body")
    m = re.search(r"未確定：候補が\s*(\d+)\s*型番", txt)
    if m:
        return {"confirmed": False, "count": int(m.group(1)), "part_number": None}
    pn = None
    m = re.search(r"型番[:：]\s*\n?\s*([A-Za-z0-9][A-Za-z0-9\-\.]+)", txt)
    if m:
        pn = m.group(1)
    return {"confirmed": "確定しました" in txt and pn is not None, "count": 1 if pn else None, "part_number": pn}


def _frame(page, name):
    fr = page.locator('#specPanel div[class*="SpecFrame_frame"]').filter(
        has=page.locator('[class*="specName"]', has_text=re.compile(rf"^\s*{re.escape(name)}\s*$")))
    if fr.count() == 0:
        names = [s["name"] for s in specs(page)]
        raise KeyError(f"仕様「{name}」が無い．ある仕様: {names}")
    return fr.first


def choose(page, name, value, timeout=15.0):
    """仕様 name の値 value を選択する．選択したあと，残りの型番の数が変わるまで待つ．"""
    before = status(page)
    fr = _frame(page, name)
    opt = fr.locator('li[role="checkbox"]').filter(has_text=re.compile(rf"^\s*{re.escape(str(value))}\s*$"))
    if opt.count():
        o = opt.first
        if o.get_attribute("aria-checked") == "true":
            return status(page)
        if o.get_attribute("aria-disabled") == "true":
            raise ValueError(f"「{name}={value}」は，ほかの条件と合わないので選べない")
        o.evaluate("e => (e.querySelector('a') || e).click()")       # 欄が畳まれていて見えない値もあるので，要素を直に押す
    else:
        num = fr.locator('input[class*="NumericSpecField"]')            # 寸法を指定する欄（例: [20-200/0.5mm 単位]）
        inputs = fr.locator('[class*="FilterByRange_wrapper"][data-type="free"] input')
        if num.count() and num.first.is_visible():
            num.first.fill(str(value))
            num.first.press("Enter")
        elif inputs.count() >= 2 and inputs.first.is_visible():
            for i in (0, 1):                                          # 範囲で絞り込む欄に，最小・最大とも同じ値を入れる
                inputs.nth(i).fill(str(value))
            inputs.nth(1).press("Enter")
        else:
            vals = [o["text"] for s in specs(page) if s["name"] == name for o in s["options"]]
            raise ValueError(f"「{name}」に値「{value}」が無い．選べる値: {vals}")
    t0 = time.time()
    while time.time() - t0 < timeout:
        page.wait_for_timeout(700)
        now = status(page)
        if now != before:
            return now
    return status(page)


def search(page, keyword, limit=30):
    """キーワードで探し，商品（シリーズ）の [(名前, ID)] を返す．"""
    page.goto(BASE + "/", wait_until="domcontentloaded", timeout=60000)
    box = page.locator("input[placeholder*='キーワード']").first
    box.wait_for(timeout=30000)
    box.fill(keyword)
    box.press("Enter")
    page.wait_for_selector("a[href*='/vona2/detail/']", timeout=45000)
    page.wait_for_timeout(2500)
    rows = page.evaluate("""() => [...document.querySelectorAll('a[href*="/vona2/detail/"]')]
                             .map(a => [a.textContent.trim(), a.getAttribute('href')])""")
    out, seen = [], set()
    for name, href in rows:
        m = re.search(r"/vona2/detail/(\w+)/", href or "")
        if not m or m.group(1) in seen or len(name) < 4 or re.fullmatch(r"[\d.]+", name):
            continue
        seen.add(m.group(1))
        out.append((name, m.group(1)))
        if len(out) >= limit:
            break
    return out


def _print_specs(page, only_open=True):
    for s in specs(page):
        opts = [o for o in s["options"] if not o["disabled"]]
        chosen = [o["text"] for o in opts if o["checked"]]
        if only_open and chosen:
            print(f"  {s['name']}: {chosen[0]}（選択済み）")
            continue
        vals = "，".join(o["text"] for o in opts[:40]) + ("…" if len(opts) > 40 else "")
        print(f"  {s['name']}: {vals}" + ("　［範囲の入力可］" if s["range"] else ""))


def _parse(args):
    pairs, rest = [], []
    for a in args:
        if "=" in a:
            k, v = a.split("=", 1)
            pairs.append((k.strip(), v.strip()))
        else:
            rest.append(a)
    return pairs, rest


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    if not a or a[0] not in ("search", "specs", "pick"):
        print(__doc__)
        return 1
    from playwright.sync_api import sync_playwright
    from .meviy import open_browser
    dest = None
    if "--import" in a:
        i = a.index("--import")
        dest = a[i + 1]
        del a[i:i + 2]
    with sync_playwright() as p:
        ctx, page = open_browser(p)
        try:
            if a[0] == "search":
                for name, sid in search(page, " ".join(a[1:])):
                    print(f"{sid}  {name}")
                return 0
            open_series(page, a[1])
            pairs, _ = _parse(a[2:])
            for k, v in pairs:
                st = choose(page, k, v)
                print(f"{k}={v}: " + (f"確定 {st['part_number']}" if st["confirmed"] else f"残り {st['count']} 型番"))
            st = status(page)
            if a[0] == "specs" or not st["confirmed"]:
                print(f"残り {st['count']} 型番．選べる値:" if not st["confirmed"] else f"確定 {st['part_number']}")
                if not st["confirmed"]:
                    _print_specs(page)
                return 0 if a[0] == "specs" else 2
            print(f"型番 {st['part_number']}")
        finally:
            ctx.close()
    if dest:
        from . import rapid
        rapid.fetch([st["part_number"]], dest)
    return 0


if __name__ == "__main__":
    sys.exit(main())
