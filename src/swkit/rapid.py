"""MISUMI RAPiD Design（SOLIDWORKS アドイン）から，型番を指定して部品モデルを取り込む．

    python -m swkit.rapid <保存先フォルダ> <型番> [<型番> ...]
    python -m swkit.rapid <保存先フォルダ> --redo        写しで保存した古い取り込み（MISUMI_parts.csv の「保存」が空欄）を取り込み直す

RAPiD Design には公開された API が無いので，画面を操作して取り込む．
  1. RAPiD Design の窓の検索欄へ型番を貼り付け，候補（型番ショートカット）を選択する
  2. 「SOLIDWORKS で、CAD モデルを開く」の「インポート」を UI オートメーションで押す
  3. SOLIDWORKS に開いたモデルの型番（プロパティ SpecNumber）を確かめる
  4. 「設計画面」の「型番付き保存」で，保存先へ MISUMI_<型番>.SLDPRT として保存して閉じる
     （SOLIDWORKS の「名前を付けて保存」で写しを作ると，RAPiD Design とのつながり（依存関係）が壊れるので使わない．
       型番の部分は RAPiD Design が書く形になる．寸法を指定する型番は小数で書かれる: SLSBH7-81.0-F6.0-M4-N4）
取り込んだモデルは MISUMI の型番・単価・出荷日のプロパティを持つ．保存先に同じ型番のファイルがあれば取り込まない．
保存したファイル名は保存先の MISUMI_parts.csv の「ファイル」の欄に書く．

前提
  - SOLIDWORKS を通常の方法で起動してあること（スクリプトから自動起動した SOLIDWORKS は RAPiD Design から見えない）
  - RAPiD Design を起動してログイン済みであること（ツール > MiSUMi RAPiD Design > 起動．ログインは人が行う）
  - 実行中は RAPiD Design の窓を最前面にして操作する．ほかの窓が前に出たら，何も送らずに止まる
"""
from __future__ import annotations

import csv
import shutil
import sys
import tempfile
import time
from pathlib import Path

import win32clipboard
import win32com.client
import win32gui

from .config import PROGID

MAIN_TITLE = "ベースモデル検索画面"          # RAPiD Design の主窓の題名
HOME_BUTTON = (40, 70)                       # 主窓の左上にある HOME ボタン
SEARCH_BOX = (760, 174)                      # HOME 画面の検索欄の位置（主窓の左上から．窓の大きさに依らず左上基準）
RAPID_SAVE = "型番付き保存"                    # MISUMI_parts.csv の「保存」の欄．空欄の行は写しで保存した古い取り込み（取り込み直す）
PROPS = ("SpecNumber", "Maker", "Class", "UnitPrice", "ViaShipDate")


class RapidError(RuntimeError):
    pass


def _uia():
    from pywinauto import Desktop
    return Desktop(backend="uia")


def _main():
    ws = [w for w in _uia().windows() if (w.window_text() or "") == MAIN_TITLE]
    if not ws:
        raise RapidError("RAPiD Design の窓が無い．SOLIDWORKS の ツール > MiSUMi RAPiD Design > 起動 で開き，ログインしておく")
    return ws[0]


def _front(w):
    """窓を最前面にする．最前面にできなければ操作しない．"""
    for _ in range(3):
        try:
            w.set_focus()
        except Exception:
            pass
        time.sleep(0.4)
        fg = win32gui.GetForegroundWindow()
        if fg == w.handle or win32gui.GetAncestor(fg, 3) == w.handle:
            return
    raise RapidError("RAPiD Design の窓を最前面にできない（ほかの窓を操作中）．操作を送らずに中止した")


def _paste(text):
    """日本語入力の状態に左右されないよう貼り付けで入れる．クリップボードは元に戻す．"""
    from pywinauto import keyboard
    win32clipboard.OpenClipboard()
    try:
        try:                                             # 元の中身を読めない（ほかのアプリが遅延描画で持っている等）ときは戻さない
            has = win32clipboard.IsClipboardFormatAvailable(win32clipboard.CF_UNICODETEXT)
            old = win32clipboard.GetClipboardData(win32clipboard.CF_UNICODETEXT) if has else None
        except Exception:
            old = None
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardText(text, win32clipboard.CF_UNICODETEXT)
    finally:
        win32clipboard.CloseClipboard()
    keyboard.send_keys("^v")
    time.sleep(0.4)
    win32clipboard.OpenClipboard()
    try:
        win32clipboard.EmptyClipboard()
        if old is not None:
            win32clipboard.SetClipboardText(old, win32clipboard.CF_UNICODETEXT)
    finally:
        win32clipboard.CloseClipboard()


def _button(w, label):
    for b in w.descendants(control_type="Button"):
        texts = [b.window_text() or ""] + [c.window_text() or "" for c in b.descendants(control_type="Text")]
        if label in [t.strip() for t in texts]:
            return b
    return None


def _close_design_windows():
    """取り込みのあとに出る「設計画面」の窓を閉じる（主窓の検索欄に重なるため）．"""
    for x in _uia().windows():
        t = x.window_text() or ""
        if t == "設計画面":
            try:
                x.close()
                time.sleep(1.0)
            except Exception:
                pass


def _home(w):
    """HOME 画面へ戻す（検索欄の位置を一定にするため）．"""
    from pywinauto import mouse
    r = w.rectangle()
    mouse.click(coords=(r.left + HOME_BUTTON[0], r.top + HOME_BUTTON[1]))
    time.sleep(3.0)


def _props(doc):
    ext = doc.Extension
    ext._FlagAsMethod("CustomPropertyManager")
    pm = ext.CustomPropertyManager("")
    pm._FlagAsMethod("Get")
    out = {}
    for n in pm.GetNames or ():
        if n in PROPS:
            out[n] = pm.Get(n)
    return out


def _sw():
    """通常起動した SOLIDWORKS へつなぐ．画面操作の直後は一時的に応答しないことがあるので，つなぎ直して待つ．"""
    last = None
    for _ in range(60):
        try:
            app = win32com.client.GetActiveObject(PROGID)
            app._FlagAsMethod("GetDocuments")
            app._FlagAsMethod("CloseDoc")
            app.GetDocuments()
            return app
        except Exception as e:
            last = e
            time.sleep(1.5)
    raise RapidError(f"通常起動した SOLIDWORKS につなげない: {last}")


def _norm(spec):
    """型番の数字の書き方の違い（81 と 81.0，F6 と F6.0）をそろえる．寸法指定の型番は RAPiD が小数で書き込む．"""
    import re
    return re.sub(r"(\d+)\.0+(?=\D|$)", lambda m: m.group(1), str(spec or "")).upper()


def _hwnd_window(title, timeout=0.0):
    """題名が title の見えている窓（UIA）．UIA の一覧に出ない子の窓もあるので，窓のハンドルから探す．"""
    t0 = time.time()
    while True:
        hs = []
        win32gui.EnumWindows(lambda h, _: hs.append(h) if win32gui.IsWindowVisible(h) and win32gui.GetWindowText(h) == title else None, None)
        if hs:
            return _uia().window(handle=hs[0])
        if time.time() - t0 >= timeout:
            return None
        time.sleep(0.5)


def _by_id(w, aid, control_type=None):
    for c in w.descendants():
        if c.element_info.automation_id == aid and (control_type is None or c.element_info.control_type == control_type):
            return c
    return None


def design_spec():
    """「設計画面」に出ている型番．仕様が決まっていなければ None．"""
    w = _hwnd_window("設計画面")
    if w is None:
        return None
    pn = None
    edits = [c for c in w.descendants(control_type="Edit") if c.element_info.automation_id == "textBox"]
    labels = [c for c in w.descendants(control_type="Text") if (c.window_text() or "").strip() == "型番："]
    if labels:                                        # 「型番：」の右にある欄
        y = labels[0].rectangle().mid_point().y
        for c in edits:
            r = c.rectangle()
            if r.top <= y <= r.bottom and r.left > labels[0].rectangle().left:
                pn = (c.window_text() or "").strip()
    if not pn or "確定" in pn:
        return None
    return pn


def save_with_spec(dest: Path, prefix="MISUMI", timeout=120.0):
    """「設計画面」の「型番付き保存」で，開いている RAPiD Design のモデルを dest/<prefix>_<型番>.SLDPRT に保存する．保存したパスを返す．

    SOLIDWORKS の「名前を付けて保存」で写しを作ると RAPiD Design とのつながりが壊れるので，必ずこのボタンで保存する．
    """
    w = _hwnd_window("設計画面", timeout=20)
    if w is None:
        raise RapidError("「設計画面」が無い（RAPiD Design のモデルが開いていない）")
    for _ in range(30):                               # 設計画面の型番の欄は，モデルが開いたあと少し遅れて埋まる
        if design_spec() is not None:
            break
        time.sleep(1.0)
    if design_spec() is None:
        raise RapidError("仕様が決まっていない（設計画面の型番が「仕様を確定してください」）．型番付き保存はできない")
    btn = _by_id(w, "btnRename", "Button")
    if btn is None:
        raise RapidError("「型番付き保存」のボタンが無い")
    btn.invoke()
    dlg = _hwnd_window("型番付き保存", timeout=20)
    if dlg is None:
        raise RapidError("「型番付き保存」の画面が出ない")
    _by_id(dlg, "tbSavePosition").iface_value.SetValue(str(dest))
    pre = _by_id(dlg, "prefix")
    _by_id(pre, "PART_EditableTextBox").iface_value.SetValue(prefix)
    suf = _by_id(dlg, "suffix")
    _by_id(suf, "PART_EditableTextBox").iface_value.SetValue("")
    for aid in ("ChkFix", "ChkDel"):                  # 軽量化（編集できなくなる）と，元のファイルの削除はしない
        c = _by_id(dlg, aid)
        if c is not None and c.is_visible() and c.get_toggle_state():
            c.toggle()
    c = _by_id(dlg, "ChkPart")                        # アセンブリのモデル（芋ねじ付きの歯車など）は，1つのパートも同時に作る
    if c is not None and c.is_visible() and not c.get_toggle_state():
        c.toggle()
    pn = _by_id(dlg, "specNumber").iface_value.CurrentValue
    stem = f"{prefix}_{pn}"
    t_start = time.time() - 2
    if Path(str(_by_id(dlg, "tbSavePosition").iface_value.CurrentValue)).resolve() != Path(dest).resolve():
        raise RapidError("保存先を入れられない")
    _by_id(dlg, "btnSaveAsRename", "Button").invoke()
    t0 = time.time()
    while time.time() - t0 < timeout:                 # 保存が終わる（画面と進捗の窓が消え，ファイルができる）まで待つ
        time.sleep(1.0)
        if _hwnd_window("型番付き保存") is not None or _hwnd_window("進捗状況") is not None:
            continue
        # パートは保存先に，アセンブリは保存先の型番のフォルダにできる．パートがあればパートを返す
        made = [f for ext in (".SLDPRT", ".SLDASM") for f in Path(dest).rglob(stem + ext) if f.stat().st_mtime >= t_start]
        if made:
            time.sleep(2.0)
            return made[0]
    raise RapidError(f"型番付き保存が終わらない: {stem}")


def fetch_one(spec, dest: Path, prefix="MISUMI"):
    """型番 spec のモデルを取り込み，「型番付き保存」で dest/<prefix>_<型番>.SLDPRT に保存する．(プロパティの辞書, 保存したパス) を返す．"""
    from pywinauto import keyboard, mouse
    # 前回の取り込みの後始末．先に「設計画面」を閉じてから，作業用の文書を閉じる
    # （設計画面がつながったままの文書を閉じると，RAPiD Design の処理が走って SOLIDWORKS がしばらく応答しなくなる）
    _close_design_windows()
    time.sleep(1.5)
    app = _sw()
    for d in app.GetDocuments() or ():
        if d.GetTitle.startswith("BaseModel"):
            app.CloseDoc(d.GetTitle)
            time.sleep(1.0)
    before = {d.GetTitle for d in (_sw().GetDocuments() or ())}
    btn = None
    for wait in (4.0, 8.0, 12.0):                     # 候補が出る前に Enter を押すと検索結果の画面へ行ってしまうので，待ちを延ばしてやり直す
        w = _main()
        _front(w)
        _home(w)
        _front(w)
        r = w.rectangle()
        mouse.click(coords=(r.left + SEARCH_BOX[0], r.top + SEARCH_BOX[1]))
        time.sleep(0.6)
        _front(w)
        keyboard.send_keys("^a{DELETE}")
        _paste(spec)
        time.sleep(wait)                              # 候補（型番ショートカット）が出るのを待つ
        _front(w)
        keyboard.send_keys("{UP}{ENTER}")             # 候補の最後が「型番ショートカット（商品詳細）」．上には検索履歴の候補が並ぶことがある
        for _ in range(8):                            # 「インポート」が出るまで待つ
            time.sleep(1.5)
            btn = _button(_main(), "インポート")
            if btn is not None:
                break
        if btn is not None:
            break
    if btn is None:
        raise RapidError(f"{spec}: 取り込みの確認画面が出ない（型番が無い，または CAD データが無い）")
    btn.invoke()
    doc = None
    for _ in range(60):                               # SOLIDWORKS にモデルが開くのを待つ
        time.sleep(2)
        app = _sw()
        for d in app.GetDocuments() or ():
            if d.GetTitle not in before and "BaseModel" in d.GetTitle:
                doc = d
        if doc is not None:
            break
    if doc is None:
        raise RapidError(f"{spec}: SOLIDWORKS にモデルが開かない")
    props = {}
    for _ in range(40):                               # RAPiD Design が型番などのプロパティを書き込むのを待つ
        time.sleep(1.5)
        try:
            props = _props(doc)
        except Exception:
            continue
        if props.get("SpecNumber") and props.get("UnitPrice"):
            break
    if _norm(props.get("SpecNumber")) != _norm(spec):
        raise RapidError(f"{spec}: 開いたモデルの型番が違う（{props.get('SpecNumber')}）")
    out = save_with_spec(dest, prefix)
    _close_design_windows()                           # 設計画面を閉じてから文書を閉じる
    time.sleep(1.5)
    app = _sw()
    for d in app.GetDocuments() or ():
        if d.GetTitle.upper().startswith(out.stem.upper()):
            app.CloseDoc(d.GetTitle)
    return props, out


def fetch(specs, dest):
    """型番のリストを取り込む．保存先に既にある型番は飛ばす．結果は dest/MISUMI_parts.csv に追記・更新する．"""
    dest = Path(dest).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    table = dest / "MISUMI_parts.csv"
    rows = {}
    if table.exists():
        rows = {r["SpecNumber"]: r for r in csv.DictReader(open(table, encoding="utf-8-sig"))}
    for spec in specs:
        old = rows.get(spec) or {}
        f_old = dest / (old.get("ファイル") or f"MISUMI_{spec}.SLDPRT")
        if old.get("保存") == RAPID_SAVE and f_old.exists():
            print(f"{spec}: 取り込み済み")
            continue
        if f_old.exists():                            # 写しで保存した古い取り込み．退避してから取り込み直す（同じ名前で保存するため）
            bak = Path(tempfile.gettempdir()) / "swkit_rapid_old" / time.strftime("%Y%m%d")
            bak.mkdir(parents=True, exist_ok=True)
            shutil.move(str(f_old), str(bak / f_old.name))
            print(f"{spec}: 写しで保存した古いファイルを {bak} へ退避して取り込み直す")
        p, out = fetch_one(spec, dest)
        rows[spec] = dict(p, SpecNumber=spec, 取り込み日=time.strftime("%Y-%m-%d"), ファイル=out.name, 保存=RAPID_SAVE)
        print(f"{spec}: {p.get('Class', '')} 単価 {p.get('UnitPrice', '?')} 円 出荷 {p.get('ViaShipDate', '?')} → {out.name}")
        with open(table, "w", newline="", encoding="utf-8-sig") as f:
            wr = csv.DictWriter(f, fieldnames=list(PROPS) + ["取り込み日", "ファイル", "保存"], restval="")
            wr.writeheader()
            wr.writerows(rows.values())
    return rows


if __name__ == "__main__":
    try:
        if sys.argv[2:] == ["--redo"]:
            tb = Path(sys.argv[1]) / "MISUMI_parts.csv"
            fetch([r["SpecNumber"] for r in csv.DictReader(open(tb, encoding="utf-8-sig")) if r.get("保存") != RAPID_SAVE], sys.argv[1])
        else:
            fetch(sys.argv[2:], sys.argv[1])
    except RapidError as err:
        sys.exit(str(err))
