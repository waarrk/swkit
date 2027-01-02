# API 一覧

ソースから自動で生成した一覧．説明は各関数の説明文の 1行目である．名前が `_` で始まるものは内部用のため載せていない．

## swkit.core

SOLIDWORKS API(COM) の薄いラッパ

| 関数 | 説明 |
| --- | --- |
| `M(obj, name, *args)` | メソッドを確実にメソッドとして呼ぶ（プロパティ取得と誤認されるのを防ぐ） |
| `call0(obj, name)` | 引数なしメソッド/プロパティのどちらでも値を得る（遅延バインディング対策） |
| `commit_free_mb()` | システム全体のコミットの空き（MB） |
| `process_memory_mb(pid)` | プロセスが確保しているメモリ（プライベートバイト）を MB で返す |

### Profile

処理の種類ごとの所要時間

| メソッド | 説明 |
| --- | --- |
| `timed(label)` | 処理の所要時間を種類ごとに積算するデコレータ |
| `span(label)` | with で囲んだ区間の所要時間を，種類 label に積算する（関数の一部だけを測るとき） |
| `report(total=None)` | 処理の種類ごとの回数と所要時間を表示し，辞書で返す |

### DialogWatch

生成中に SOLIDWORKS が出したダイアログを，別スレッドで窓を見張って記録する

| メソッド | 説明 |
| --- | --- |
| `__init__(pid, period=0.5)` |  |
| `run()` |  |
| `stop()` | 見張りを止め，出たダイアログの一覧（題名，本文，出ていた秒数，自動で押したか）を返す |

### SW



| メソッド | 説明 |
| --- | --- |
| `__init__(params=None, close_root=None)` | SOLIDWORKS に接続し，生成中だけ画面更新と視点のアニメーションを止める |
| `restore()` | 変更した SOLIDWORKS の設定を元に戻す |
| `quiet(doc, on=True)` | 文書の画面更新とフィーチャツリー更新を止める（on=False で戻す） |
| `new_part()` | 新しい部品を作り，Part を返す |
| `new_asm()` | 新しいアセンブリを作り，Asm を返す |
| `open(path, kind=None)` | 部品またはアセンブリを開き，文書オブジェクトを返す |
| `activate(doc)` | 文書を前面にする |
| `close_under(root)` | root 配下に保存された文書だけを閉じる |
| `transform(rows, t_mm)` | rows: 部品の x,y,z 軸がアセンブリ座標で向く単位ベクトル 3本 |

### Sketch

拘束と駆動寸法で完全定義するスケッチ

| メソッド | 説明 |
| --- | --- |
| `__init__(owner, base, feature, revolve=False, edit=False)` | 基準平面にスケッチを開く |
| `val(e)` | 式を設計値で評価して数値 mm を返す |
| `centerline(length)` | 回転軸 |
| `poly(pts, close=True, free=())` | 折れ線 |
| `rect(u0, u1, v0, v1)` | 辺が軸に平行な長方形 |
| `circle(u, v, d)` | 中心 (u, v)，直径 d の円 |
| `half_circle(r, upper)` | 原点中心の半円弧（筒受けの受け面） |
| `arc(p0, p1, r, toward, concentric=None, center=None)` | p0 から p1 への円弧（劣弧） |
| `point(u, v)` | 位置決め用の点（レイアウトで構成部品を合致させる相手） |
| `hole_points(pts)` | 穴位置スケッチの点 |
| `drop_point(uv)` | 面内の位置 uv にあるスケッチ点を消す（穴ウィザードが置いた余分な点） |
| `convert(pts, construction=False)` | エンティティ変換: モデル座標 pts (x, y, z) mm を通る既存のエッジを，このスケッチへ投影する |
| `offset(segs, d, toward)` | オフセット: 線 segs（convert の戻り値など）を距離 d だけ平行に移した線を作る |
| `define()` | 拘束と寸法を付けて完全定義にする |

### Doc



| メソッド | 説明 |
| --- | --- |
| `__init__(sw, doc, params=None)` | 文書を包み，関係式の管理を始める |
| `warn(msg)` | 警告を記録して表示する |
| `solve_equations()` | ためておいた関係式をまとめて評価する |
| `save_as(path)` | 関係式を評価してから名前を付けて保存する |
| `save()` | 関係式を評価してから上書き保存する |
| `rebuild()` | 関係式を評価して再構築する |
| `set_prop(name, value)` | ユーザー定義プロパティを設定する |
| `export(path)` | STEP などの形式で書き出す |
| `section(base='front', on=True, reverse=False)` | 基準平面 base（front / top / right）で切った断面表示にする |
| `edges(on=True)` | 表示を「エッジ付きシェイディング」にする（on=False でシェイディングだけに戻す） |
| `image(path, view=7)` | 形だけの画像を書き出す（スケッチ・平面・軸・原点は隠す） |
| `planes()` | 正面・平面・右側面（言語に依らず先頭 3つの参照平面） |
| `plane_names()` | 正面・平面・右側面の名前を返す |
| `ref_plane(j, expr)` | 軸 j（0 = X, 1 = Y, 2 = Z）に垂直で，座標が expr の基準平面 |
| `planes_of(doc)` | 文書の正面・平面・右側面の名前 |
| `title()` | 文書の題名を返す |
| `mass()` | (質量 kg, 体積 m3, 重心 mm) |
| `val(e)` | 式を設計値で評価して数値 mm を返す |
| `link(dim, expr, scale=1.0)` | 寸法 dim を式 expr につなぐ |
| `link_feature(feat, expr)` | フィーチャの寸法（板厚・フィレット半径など）を式につなぐ |
| `hole(base, w, pts, size, name, from_pos=True, depth=None, thread=None, scope=None, slot=None, pick=None)` | 穴ウィザードで規格のキリ穴（size="Ø5.5"）またはタップ穴（size="M4"）をあける |

### Part

加工工程ごとにフィーチャを分けて作る部品

| メソッド | 説明 |
| --- | --- |
| `__init__(sw, doc, params=None)` | 部品の文書を包む |
| `set_material(name, db='SOLIDWORKS Materials')` | SOLIDWORKS の材料を割り当てる |
| `set_density(rho)` | 密度 kg/m3 を設定する |
| `set_color(rgb, transparency=0.0)` | 色と透明度を設定する |
| `sketch(base, revolve=False)` | base: front / top / right |
| `extrude_mid(t, name)` | スケッチ面を中心に両側へ合計 t（板厚，またはほぞの厚さ） |
| `revolve(name, cut=False)` | スケッチ内の中心線まわりに 360°（旋削） |
| `cut_through(name)` | スケッチ面の両側へ全貫通（窓・角穴の切り抜き） |
| `base_flange(width, t, r, name)` | 板金のベースフランジ |
| `sketch_face(base, w, at=(0, 0), from_pos=True)` | 部品の平らな面にスケッチを開く |
| `sketched_bend(angle, r, fixed, name, flip=False)` | 板金の平らな面に描いた 1本の線で板を折る（スケッチ曲げ） |
| `cable(pts, d, name)` | 点列 pts（モデル座標 mm）を通る 3D スプラインに沿った丸断面のケーブル |
| `keep_sketch(name)` | フィーチャにせずスケッチのまま残す（レイアウト用） |
| `find_edges(pts)` | モデル座標 (x, y, z) mm の点を通るエッジを返す |
| `fillet(pts, r, name)` | pts を通るエッジに半径 r のフィレット |
| `chamfer(pts, c, name)` | pts を通るエッジに C 面取り（45°） |
| `axis_x()` | X 軸（正面∩平面）の基準軸 |
| `mirror(feats, plane, name)` | フィーチャを基準平面 plane（front / top / right）で対称に写す |
| `circular(feats, n, name)` | フィーチャを中心軸まわりに等配 n 個 |
| `linear(feats, pitch, expect_x, name)` | カットフィーチャを中心軸（X）方向へピッチ pitch で 2個に並べる |

### Asm

構成部品はレイアウトスケッチと基準平面に合致で拘束する

| メソッド | 説明 |
| --- | --- |
| `__init__(sw, doc, params=None)` | アセンブリの文書を包む |
| `stem()` | 拡張子を除いた文書名を返す |
| `insert(path, rows=((1, 0, 0), (0, 1, 0), (0, 0, 1)), t=(0, 0, 0))` | 構成部品を姿勢 rows・位置 t(mm) の近くに置く |
| `mate(kind, e1, e2)` | 2つの要素を合致させる |
| `mate_distance(comp, what, j, expr)` | 構成部品の基準平面 what を，アセンブリの既定の平面（軸 j に垂直）から式 expr の距離に合致させる |
| `place(path, rows=((1, 0, 0), (0, 1, 0), (0, 0, 1)), t=(0, 0, 0), distance=False)` | 軸に平行な姿勢の構成部品を，基準平面 3枚との一致で拘束する |
| `sketch(base, plane=None)` | アセンブリのレイアウトスケッチ |
| `keep_sketch(name)` | スケッチを閉じ，名前を付けてレイアウトスケッチとして残す |
| `axis_x()` | X 軸（正面∩平面）の基準軸 |
| `circular(comp, n, name)` | 構成部品を中心軸まわりに等配 n 個（構成部品の円形パターン） |
| `axis_of(axis='x')` | 基準平面 2枚の交線の基準軸（x / y / z） |
| `linear(comp, n, pitch, name, axis='x')` | 構成部品の直線パターン |
| `driven(comp, host, feature, name)` | パターン駆動構成部品パターン |
| `leaves()` | 部品の構成部品をすべて返す（サブアセンブリの中も含む） |
| `show_only(keep=None)` | keep(名前) が真の部品だけを表示する |
| `unconstrained()` | 完全に拘束されていない構成部品の名前 |
| `interference()` | 干渉している部品対の一覧 [(名前1, 名前2, 体積 mm3)] |

## swkit.project

設計プロジェクトの共通処理

| 関数 | 説明 |
| --- | --- |
| `shape_source(kit, part=True)` | 形を決める swkit のソース（core.py の該当部分と vendor.py） |
| `cached_part(fn)` | 部品を作るメソッドに付ける |

### Project



| メソッド | 説明 |
| --- | --- |
| `__init__(params, cad_root, labels=None, use_cache=True)` | params: 設計パラメータのモジュール |
| `new_part()` | 新しい部品を作り，Part を返す |
| `new_asm(path)` | 新しいアセンブリを作って path に保存し，Asm を返す |
| `finish(part, path, mat, color=GREY, transparency=0.0, mass=None, **props)` | 材料・色・プロパティを設定して保存する |
| `vendor(src, dst, rows, origin, mat, mass, color=ORANGE, axis=False, **props)` | メーカー配布の 3D データを取り込み，原点と向きをそろえて既製品の部品として保存する |
| `existing(path, rho=None)` | 既にある部品ファイル（RAPiD Design で取り込んだ MISUMI 品など）を，作り直さずに既製品として登録する |
| `kit(path, fn, title=None)` | 組になった部品をサブアセンブリにまとめ，部品と同じ名前で置けるようにする |
| `record(name, rows, t, unit, comp=None)` | 配置した 1個の質量・体積・重心を控える |
| `place(asm, name, rows=I3, t=(0, 0, 0), unit='', distance=False)` | 軸に平行な姿勢の部品を，アセンブリの基準平面 3枚に一致させて拘束する |
| `ring_of(asm, name, x, pcd, n, unit, label)` | X 軸まわりの PCD 上の 1個を合致で拘束し，構成部品の円形パターンで n 個にする |
| `row_of(asm, name, t, pitch, n, unit, label, rows=I3)` | 位置 t の 1個を合致で拘束し，構成部品の直線パターンで X の + 方向へ n 個に並べる |
| `group_of(asm, items, pitch, n, label, axis='x', distance=False)` | 組になった部品をまとめて，構成部品の直線パターンで軸 axis の + 方向へ n 組に並べる |
| `follow_of(asm, items, host, feature, label, distance=False)` | パターン駆動構成部品パターン |
| `comps(top, unit, name, first_only=False)` | トップアセンブリから見た，サブアセンブリ unit の中の部品 name の構成部品 |
| `shared_hole(base, w, pts, size, name, targets, depth, from_pos=True)` | 相手部品と共締めする穴の宣言 |
| `build(top_path, units, holes=(), layout=None, title=None, out_dir=None, image_dir=None, prefix='asm')` | アセンブリから設計する手順をまとめて実行する |
| `top_extras(top, reuse=False)` | ユニットに入らない配置（既存のアセンブリ，組，トップに直接置く部品） |
| `outputs(top, subs, out_dir, image_dir, step_path, prefix)` | 拘束状態・干渉・質量・画像・STEP を出力する |
| `cached_out(group, fn, files, folders=('',), extra='')` | 図などの出力を控える |

## swkit.vendor

メーカー配布の 3D データ（STEP / IGES / SLDPRT）を調べて，既製品の部品として取り込む

| 関数 | 説明 |
| --- | --- |
| `load(sw, path)` | STEP / IGES / SLDPRT を開いて文書を返す |
| `bodies(doc)` | ソリッドとサーフェスの全ボディ |
| `bbox(doc)` | 全ボディを囲む箱 (min xyz, max xyz) mm |
| `cylinders(doc, min_r=1.0)` | 円筒面の (半径 mm, 軸上の点 mm, 軸方向) を面積の大きい順に返す |
| `planes(doc, axis, tol=0.001)` | 法線が axis（0/1/2）に平行な平面の，軸方向の位置 mm → 面積 mm2 |
| `align(doc, rows, origin)` | ボディを動かして，部品の原点と向きを決まった形にそろえる |
| `main()` |  |

## swkit.rapid

MISUMI RAPiD Design（SOLIDWORKS アドイン）から，型番を指定して部品モデルを取り込む

| 関数 | 説明 |
| --- | --- |
| `design_spec()` | 「設計画面」に出ている型番 |
| `save_with_spec(dest, prefix='MISUMI', timeout=120.0)` | 「設計画面」の「型番付き保存」で，開いている RAPiD Design のモデルを dest/<prefix>_<型番>.SLDPRT に保存する |
| `fetch_one(spec, dest, prefix='MISUMI')` | 型番 spec のモデルを取り込み，「型番付き保存」で dest/<prefix>_<型番>.SLDPRT に保存する |
| `fetch(specs, dest)` | 型番のリストを取り込む |

## swkit.meviy

meviy（ミスミの加工品の見積りサービス）に加工品を入れ，作れるかどうかと見積りを読み取る

| 関数 | 説明 |
| --- | --- |
| `wait(page, cond, what, timeout_s=60, step_ms=250)` | cond() が真になるまで待つ |
| `lines(page)` | 画面の文字を行ごとに返す |
| `visible(loc)` |  |
| `press(page, label)` | 見積りのためのボタンを押す |
| `open_browser(p, headless=False)` | インストール済みの Chrome を専用のプロファイルで開く |
| `logged_in(page)` |  |
| `start(p)` | ブラウザを開き，マイページが使える状態になるまで待つ |
| `login()` | ブラウザを開き，人がログインを終えるまで待つ（最長 15分） |
| `hide_overlays(page)` | 一覧の上にかぶさる小窓（アップロード完了の一覧，案内）を隠す |
| `folder_label(page, name)` | 左のフォルダ一覧にある name の行（同じ名前が複数あれば 1つ目） |
| `settled(page, selector, what, timeout_s=15, allow_empty=False)` | selector に当たる要素の数が 1秒変わらなくなるまで待つ |
| `folders_loaded(page)` | 左のフォルダ一覧が出そろうまで待つ |
| `segments(path)` | 「親/子/孫」の道筋をフォルダ名の並びにする |
| `tree_label(page, name, after=None)` | 左のフォルダ一覧で name の行を返す（無ければ None） |
| `child_rows(page, name)` | 今いるフォルダの一覧で，名前が name の行の数 |
| `goto_top(page)` | マイページの直下へ戻る |
| `ensure_folder(page, name)` | フォルダが無ければ作る |
| `enter_folder(page, name, expect_rows=True)` | フォルダに入り，一覧が出るまで待つ |
| `row_of(page, file_name)` |  |
| `has_viewer_link(page, file_name)` |  |
| `upload(page, folder, files)` | フォルダに入り，まだ無い部品ファイルをアップロードして，一覧に出そろうまで待つ |
| `set_method(page, file_name, method)` | 一覧で加工方法を合わせる |
| `viewer_ready(page)` |  |
| `close_notice(page)` | ビューアを開いたときの小窓を閉じ，先へ進めない理由があればそれを返す（無ければ空） |
| `set_method_in_viewer(page, method)` | ビューアの加工方法を合わせる |
| `set_material(page, tab, material, surface_word)` | 材質と表面処理を選択する |
| `quote_state(page)` | 見積りの進み具合 |
| `cautions_of(t)` | 画面の文字から注意事項の欄を抜き出す |
| `parse(t)` | 画面の文字から 型番・単価（1個）・出荷日・状態 を拾う |
| `prices_of(t)` | 画面の文字から，金額をすべて拾う |
| `at_quantity(prices, qty)` | 数量 qty のときの単価・出荷日・小計を，数量スライド割引の表から求める |
| `quote(page, ctx, folder, plan, out, details=False)` | 計画の部品に加工方法と材質を設定し，見積りを読む |
| `caution_details(page, out=None, stem='')` | 開いているビューアで，注意事項を 1件ずつ開いて説明の文を読む |
| `requirements(found)` | 注意事項の説明から「どの寸法を，いまの値から，いくつ以上にするか」を抜き出す |
| `check(page, ctx, folder, row, file, name, out)` | 1 部品を名前 name でアップロードし，見積りと注意事項の詳細を読む |
| `read_cautions(page, folder, file_name, out, stem)` | 部品の注意事項を 1件ずつ開いて，説明の文と画面を残す |
| `read_plan(path, only=())` |  |
| `save(path, results, partial)` |  |
| `main(argv=None)` | コマンドラインの入口 |

### Waits

待った場所と秒数の記録

| メソッド | 説明 |
| --- | --- |
| `add(what, dt, ok)` |  |
| `report()` |  |

## swkit.docgen

Markdown の原稿から，顧客へ提出できる体裁の文書（Word と PDF）を作る

| 関数 | 説明 |
| --- | --- |
| `parse(path)` | 原稿を文書情報と本文に分ける |
| `build(src)` | 原稿から Word 文書を作り，保存先のパスを返す |
| `to_pdf(docx)` | Word で開いて目次とページ番号を計算し，docx を保存し直して PDF を書き出す |
| `main()` | コマンドラインから Word と PDF を生成する |

### Register

文書管理台帳

| メソッド | 説明 |
| --- | --- |
| `__init__(path)` | 文書管理台帳を読む |
| `find(src)` | 原稿の上位フォルダから文書管理台帳を探す |
| `row(number)` | 文書番号の行を返す |
| `check(meta, src)` | 原稿の文書番号・名称・版を台帳と照合し，合わなければ中止する |
| `issued(meta, src, out)` | 発行した版・発行日・状態・提出物の場所を台帳に書き戻す |

## swkit.audit

モデルの中の「使われていない基準平面」と「無駄なスケッチ」を数える（点検用）

| 関数 | 説明 |
| --- | --- |
| `audit(sw, path)` | 1つの文書の基準平面とスケッチを数え，使われていないものを返す |
| `main()` | コマンドラインから点検を実行する |

## swkit.cli

swkit のコマンド

| 関数 | 説明 |
| --- | --- |
| `installed_solidworks()` | 入っている SOLIDWORKS の一覧 [(COM 名, 年, 実行ファイル)] |
| `find_templates(exe)` | SOLIDWORKS の既定の場所から部品・アセンブリのテンプレートを探す |
| `load_config()` | PC ごとの設定ファイルを読む |
| `doctor()` | 環境を点検して結果を表示する |
| `install_skill()` | 設計者スキルを利用者のスキルフォルダへ入れる |
| `setup()` | 設定ファイルを作り，設計者スキルを入れ，環境を点検する |
| `new(name, where='.', code=None, into=False)` | プロジェクトの骨組みを作る |
| `main(argv=None)` | コマンドを解釈して実行する |

## swkit.config

PC ごとに違う設定

## swkit.session

起動済みの SOLIDWORKS に限定して接続する

| 関数 | 説明 |
| --- | --- |
| `sessions(pid=None)` | ROT の PID 付き登録を列挙する |
| `attach(pid=None, year=None)` | 条件に一致する既存セッションが1件のときだけ COM アプリケーションを返す |

### Session

起動中のプロセスとアクティブ文書

| メソッド | 説明 |
| --- | --- |
| `year` | SOLIDWORKS のリリース年 |

## swkit.inspection

既存アセンブリの部品特定，編集前後の比較，ツリーの整理

| 関数 | 説明 |
| --- | --- |
| `component(doc, name, direct=False)` | 直下限定，階層パス指定，または一意な末尾名で部品を取得する |
| `diagnostics(doc)` | 直下のフィーチャと合致を調べ，名前・種類・エラーコード・警告フラグを返す |
| `snapshot(doc, direct=False)` | 階層パス別に配置・参照・抑制状態と組立の診断結果を取得する |
| `compare(before, after, position_mm=0.001, angle_deg=0.001, exclude=())` | 差分を種類別に返す |
| `group_components(doc, label, names)` | 直下部品を新規フォルダにまとめて所属を照合する |

## swkit.local_cad

購入品のローカル照合と参照調査

| 関数 | 説明 |
| --- | --- |
| `lookup(tables, maker, spec)` | UTF-8 の管理表（Maker, SpecNumber, ファイル）を基にローカル CAD を完全一致で探す |
| `references(app, documents, targets)` | 保存済み図面・組立の直接参照を調べる |

### Match

照合結果，候補パス，管理表の根拠行

| メソッド | 説明 |
| --- | --- |
| `path` | 一致が一意のときだけファイルパスを返す |

## swkit.measurement

既存部品を読み取って計測する

| 関数 | 説明 |
| --- | --- |
| `interference_at(app, moving, fixed, delta_mm)` | 組立座標で仮想移動した部品と固定部品の共通体積（mm³）を返す |
| `port_faces(feature)` | 円筒・円すいの面，種別，概略境界箱（モデル座標 mm）を列挙する |
| `corner_edges(body, length_mm, midpoint_mm, tol_mm=0.001)` | 板厚方向など，長さと中点が指定範囲に入る直線エッジをすべて返す |
| `mass_groups(groups)` | 同一組立の区分名→部品列から区分別の（質量 kg，重心 mm）を返す |

## swkit.sections

三角形近似による断面の計測

| 関数 | 説明 |
| --- | --- |
| `mesh_mm(component)` | 部品の表示用三角形を組立座標の配列 (N, 3, 3) に変換する（mm） |
| `section_lines(mesh, height_mm, axis=1)` | 断面線 (N, 2, 2) を返す |
| `regions(lines, decimals=4)` | 閉領域（面積降順），切断線，端点が開いた線，不正リングの順に返す |

## swkit.watchdog

Run a SOLIDWORKS automation worker under independent Windows supervision.

| 関数 | 説明 |
| --- | --- |
| `emit(event, pid, **details)` |  |
| `window_status(pid)` | Return True/False for visible windows, or None when no window is observable. |
| `stop_worker(worker)` |  |
| `supervise(pid, command, poll_interval=2.0, hang_warning=30.0, timeout=300.0, report_interval=30.0)` | COMワーカーを実行し，別プロセスで死活・GUI応答・経過時間を発報する |
| `main(argv=None)` |  |

## swkit.assembly_edit

既存組立を編集し，保存前に配置と診断を照合する

| 関数 | 説明 |
| --- | --- |
| `mates_for(doc, names)` | 直下部品の完全名に関係する合致を，フィーチャと参照名の組で返す |
| `rebind_locks(app, doc, anchor, transforms, mate_names)` | 指定した直下部品のみ合致を解除し，指定姿勢で基準部品へのロック合致を付ける |
| `reorganize(doc, names, target_name)` | 直下部品を既存の直下サブアセンブリに移し，全構成の姿勢を照合する |
| `fixture_interference(app, doc, names, template=None)` | 保存済みの解決済み部品を検査用組立に再現し，元組立を変更せず干渉を求める |

## swkit.relocate

保存済みCADファイルの参照変更を支援する

| 関数 | 説明 |
| --- | --- |
| `copy_and_retarget(app, old_path, new_path, referring_documents)` | 明示された閉じた参照元を複製先へ切り替える |

## swkit.sweep

三角形外形と平行移動の掃引包絡を求める

| 関数 | 説明 |
| --- | --- |
| `mesh_bounds(mesh)` | 三角形配列の最小・最大座標を返す（mm） |
| `swept_bounds(bounds, start_mm, end_mm)` | 直線移動する境界箱の全行程包絡を返す（mm） |
| `sweep_intervals(moving, fixed, start_mm, end_mm)` | 直線移動する境界箱が固定箱と厳密に重なる行程の割合を返す |

## swkit.image_check

画像の対象文書と書き出し結果を照合する

| 関数 | 説明 |
| --- | --- |
| `check_image(path, minimum_deviation=4.0)` | 画像のサイズと RGB の最大標準偏差を返し，単色に近い出力を拒否する |
| `checked_image(doc, path, view=7, minimum_deviation=4.0)` | 対象文書を確認して画像を書き出し，生成内容を照合する |

## swkit.part_edit

部品の指定フィーチャを保存せず差し替え，穴形状を照合する

| 関数 | 説明 |
| --- | --- |
| `replace_body_feature(doc, feature_name, body, expected_body_count=1)` | 指定フィーチャのソリッドを差し替える |
| `cylinder_dimensions(feature, axis, tolerance=1e-06)` | 指定方向の円筒面の中心線位置・径・軸方向範囲を mm で返す |
| `check_holes(feature, axis, expected, tolerance_mm=0.05)` | 期待する（中心2成分，径，軸方向範囲）と実体円筒面を照合し，不一致を返す |

## swkit.tube

直線と一定半径の円弧で配管経路を計算し，STEPへ書き出す

| 関数 | 説明 |
| --- | --- |
| `fillet_route(points_mm, radius_mm)` | 折曲点を指定半径で丸め，接線と円弧中点から経路を求める |
| `export_hollow_step(route, outer_diameter_mm, inner_diameter_mm, path)` | 同一中心線から中空ソリッドを生成し体積を照合して STEP を保存する（swkit[tube]） |

## swkit.lifecycle

明示された既存セッションの文書保存と正常終了を支援する

| 関数 | 説明 |
| --- | --- |
| `open_documents(app)` | 文書のパスと未保存フラグを列挙する |
| `save_documents(app, paths)` | 指定した保存済みパスの文書だけを保存し，エラーを照合する |
| `exit_session(pid, year, timeout=60.0)` | 指定PIDと版を照合し，全文書の未保存がない場合だけ正常終了する |
| `restart_session(pid, year, executable, timeout=60.0)` | 指定セッションを正常終了し，明示した実行ファイルから起動してPIDを返す |
