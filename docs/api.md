# API 一覧

ソースから自動で生成した一覧．説明は各関数の説明文の 1行目である．名前が `_` で始まるものは内部用のため載せていない．

## swkit.core

SOLIDWORKS API(COM) の薄いラッパ。

| 関数 | 説明 |
| --- | --- |
| `M(obj, name, *args)` | メソッドを確実にメソッドとして呼ぶ（プロパティ取得と誤認されるのを防ぐ）。 |
| `call0(obj, name)` | 引数なしメソッド/プロパティのどちらでも値を得る（遅延バインディング対策）。 |
| `commit_free_mb()` | システム全体のコミットの空き（MB）．取れなければ 0． |
| `process_memory_mb(pid)` | プロセスが確保しているメモリ（プライベートバイト）を MB で返す。取れなければ 0。 |

### Profile

処理の種類ごとの所要時間。入れ子になった処理は、内側の時間を外側から引いて重複なく数える。

| メソッド | 説明 |
| --- | --- |
| `timed(label)` | 処理の所要時間を種類ごとに積算するデコレータ． |
| `span(label)` | with で囲んだ区間の所要時間を、種類 label に積算する（関数の一部だけを測るとき）。 |
| `report(total=None)` | 処理の種類ごとの回数と所要時間を表示し，辞書で返す． |

### DialogWatch

生成中に SOLIDWORKS が出したダイアログを記録する（別スレッドで窓を見張る）。

| メソッド | 説明 |
| --- | --- |
| `__init__(pid, period=0.5)` |  |
| `run()` |  |
| `stop()` | 見張りを止め、出たダイアログの一覧（題名、本文、出ていた秒数、自動で押したか）を返す。 |

### SW



| メソッド | 説明 |
| --- | --- |
| `__init__(params=None, close_root=None, keep_open=None)` | SOLIDWORKS に接続し，生成中だけ画面更新と視点のアニメーションを止める．params は設計値のモジュール． |
| `restore()` | 変更した SOLIDWORKS の設定を元に戻す．終了時に必ず呼ぶ． |
| `quiet(doc, on=True)` | 文書の画面更新とフィーチャツリー更新を止める（on=False で戻す）。表示モードでは止めない。 |
| `new_part()` | 新しい部品を作り，Part を返す． |
| `new_asm()` | 新しいアセンブリを作り，Asm を返す． |
| `open(path, kind=None)` | 部品またはアセンブリを開き，文書オブジェクトを返す． |
| `activate(doc)` | 文書を前面にする．寸法へ関係式を付ける前に必要となる． |
| `close_under(root)` | root 配下に保存された文書だけを閉じる。ほかに開いている文書には触れない。 |
| `transform(rows, t_mm)` | rows: 部品の x,y,z 軸がアセンブリ座標で向く単位ベクトル 3本。t_mm: 原点位置。 |

### Sketch

拘束と駆動寸法で完全定義するスケッチ。

| メソッド | 説明 |
| --- | --- |
| `__init__(owner, base, feature, revolve=False, edit=False)` | 基準平面にスケッチを開く．Part.sketch と Asm.sketch から呼ばれる． |
| `val(e)` | 式を設計値で評価して数値 mm を返す． |
| `centerline(length)` | 回転軸。原点から +u 方向。 |
| `poly(pts, close=True, free=())` | 折れ線。水平・鉛直の辺には拘束を付け、位置を式ごとの寸法で決める。 |
| `rect(u0, u1, v0, v1)` | 辺が軸に平行な長方形．4辺の位置を式で与える． |
| `circle(u, v, d)` | 中心 (u, v)，直径 d の円． |
| `half_circle(r, upper)` | 原点中心の半円弧（筒受けの受け面）。端点は同じ位置にある線の端点と結合される。 |
| `arc(p0, p1, r, toward, concentric=None, center=None)` | p0 から p1 への円弧（劣弧）。半径 r は式につなぐ。 |
| `point(u, v)` | 位置決め用の点（レイアウトで構成部品を合致させる相手）。 |
| `hole_points(pts)` | 穴位置スケッチの点。穴ウィザードが置いた点はそのまま使い、残りを追加する。 |
| `drop_point(uv)` | 面内の位置 uv にあるスケッチ点を消す（穴ウィザードが置いた余分な点）。 |
| `convert(pts, construction=False)` | エンティティ変換: モデル座標 pts (x, y, z) mm を通る既存のエッジを、このスケッチへ投影する。 |
| `offset(segs, d, toward)` | オフセット: 線 segs（convert の戻り値など）を距離 d だけ平行に移した線を作る。距離の寸法は式につなぐ。 |
| `define()` | 拘束と寸法を付けて完全定義にする．フィーチャを作る操作から自動で呼ばれる． |

### Doc



| メソッド | 説明 |
| --- | --- |
| `__init__(sw, doc, params=None)` | 文書を包み，関係式の管理を始める． |
| `warn(msg)` | 警告を記録して表示する． |
| `solve_equations()` | ためておいた関係式をまとめて評価する。 |
| `save_as(path)` | 関係式を評価してから名前を付けて保存する． |
| `save()` | 関係式を評価してから上書き保存する． |
| `rebuild()` | 関係式を評価して再構築する． |
| `update()` | 関係式を評価し，変わった所だけを再構築する（保存済みのファイルを使い回すとき）． |
| `set_prop(name, value)` | ユーザー定義プロパティを設定する． |
| `set_props(props, config='auto')` | プロパティをまとめて設定する． |
| `export(path)` | STEP などの形式で書き出す．形式は拡張子で決まる．書き出し先のフォルダが無ければ作る（無いと黙って失敗する）． |
| `section(base='front', on=True, reverse=False)` | 基準平面 base（front / top / right）で切った断面表示にする。on=False で元に戻す。 |
| `edges(on=True)` | 表示を「エッジ付きシェイディング」にする（on=False でシェイディングだけに戻す）。図の形の境目を線で見せる。 |
| `image(path, view=7)` | 形だけの画像を書き出す（スケッチ・平面・軸・原点は隠す）。エッジ付きシェイディングで出す。 |
| `planes()` | 正面・平面・右側面（言語に依らず先頭 3 つの参照平面）。1 回探したら覚えておく。 |
| `ref_name(name)` | 基準（基準平面・基準軸・レイアウトスケッチ）の名前．部品ではそのまま．アセンブリは番号を付ける（Asm.ref_name）． |
| `plane_names()` | 正面・平面・右側面の名前を返す． |
| `ref_plane(j, expr)` | 軸 j（0 = X, 1 = Y, 2 = Z）に垂直で、座標が expr の基準平面。0 なら既定の平面を返す。 |
| `planes_of(doc)` | 文書の正面・平面・右側面の名前。 |
| `title()` | 文書の題名を返す． |
| `mass()` | (質量 kg, 体積 m3, 重心 mm)。 |
| `val(e)` | 式を設計値で評価して数値 mm を返す． |
| `linkable(expr)` | 式 expr を関係式にするか．LINK と設計値のモジュールの SHARED で決める． |
| `link(dim, expr, scale=1.0)` | 寸法 dim を式 expr につなぐ。scale=2 は半径の式を直径寸法へつなぐ場合。 |
| `note_loose(*exprs)` | 寸法にならない所に使った式を控える．その設計変数が変わったら，書き換えではなく作り直す． |
| `note_dim(dim, expr, scale=1.0)` | 式の値で決まる寸法を控える（値だけを変えたときに書き換える）． |
| `dim_record()` | 控えた寸法を [{name, expr, scale, sign}] にする（寸法の名前は今の名前．フィーチャの名前を変えたあとに呼ぶ）． |
| `rewrite(record)` | 控えた寸法（dim_record）とグローバル変数を，今の設計値に書き換えて再構築する． |
| `link_feature(feat, expr)` | フィーチャの寸法（板厚・フィレット半径など）を式につなぐ。 |
| `hole(base, w, pts, size, name, from_pos=True, depth=None, thread=None, scope=None, slot=None, pick=None)` | 穴ウィザードで規格のキリ穴（size="Ø5.5"）またはタップ穴（size="M4"）をあける。 |

### Part

加工工程ごとにフィーチャを分けて作る部品。寸法は設計パラメータの関係式で駆動する。

| メソッド | 説明 |
| --- | --- |
| `__init__(sw, doc, params=None)` | 部品の文書を包む． |
| `set_material(name, db='SOLIDWORKS Materials')` | SOLIDWORKS の材料を割り当てる． |
| `set_density(rho)` | 密度 kg/m3 を設定する． |
| `set_color(rgb, transparency=0.0)` | 色と透明度を設定する． |
| `add_config(name, suppress=(), comment='')` | 構成を足し，suppress に挙げたフィーチャ（名前）をその構成だけで抑制する．もとの構成に戻して返る． |
| `sketch(base, revolve=False)` | base: front / top / right。スケッチ平面は部品の加工基準に合わせた基準平面を使う。 |
| `extrude_mid(t, name)` | スケッチ面を中心に両側へ合計 t（板厚、またはほぞの厚さ）。 |
| `revolve(name, cut=False)` | スケッチ内の中心線まわりに 360°（旋削）。 |
| `cut_through(name)` | スケッチ面の両側へ全貫通（窓・角穴の切り抜き）。 |
| `base_flange(width, t, r, name)` | 板金のベースフランジ。開いた輪郭（曲げ断面）をスケッチ面の両側へ合計 width 押し出す。 |
| `sketch_face(base, w, at=(0, 0), from_pos=True)` | 部品の平らな面にスケッチを開く。base: 面の向き（front / top / right）、w: 法線方向の位置、at: 面内の 1 点。 |
| `sketched_bend(angle, r, fixed, name, flip=False)` | 板金の平らな面に描いた 1 本の線で板を折る（スケッチ曲げ）。平板を抜いてから曲げる工程をそのまま表す。 |
| `cable(pts, d, name)` | 点列 pts（モデル座標 mm）を通る 3D スプラインに沿った丸断面のケーブル。ほかのボディとは結合しない。 |
| `keep_sketch(name)` | フィーチャにせずスケッチのまま残す（レイアウト用）。 |
| `find_edges(pts)` | モデル座標 (x, y, z) mm の点を通るエッジを返す。表示の向きに左右されないよう形状から探す。 |
| `fillet(pts, r, name)` | pts を通るエッジに半径 r のフィレット。半径は式につなぐ。 |
| `chamfer(pts, c, name)` | pts を通るエッジに C 面取り（45°）。 |
| `axis_x()` | X 軸（正面∩平面）の基準軸。旋削部品の中心軸で、パターンの基準に使う。 |
| `mirror(feats, plane, name)` | フィーチャを基準平面 plane（front / top / right）で対称に写す。 |
| `circular(feats, n, name)` | フィーチャを中心軸まわりに等配 n 個。 |
| `linear(feats, pitch, expect_x, name)` | カットフィーチャを中心軸（X）方向へピッチ pitch で 2 個に並べる。 |

### Asm

構成部品はレイアウトスケッチと基準平面に合致で拘束する。固定は使わない。

| メソッド | 説明 |
| --- | --- |
| `__init__(sw, doc, params=None)` | アセンブリの文書を包む． |
| `ref_name(name)` | 基準の名前に，文書の中でいちばん大きい番号 + 10 を 4 桁で付ける．すでに番号が付いていればそのまま． |
| `stem()` | 拡張子を除いた文書名を返す． |
| `insert(path, rows=((1, 0, 0), (0, 1, 0), (0, 0, 1)), t=(0, 0, 0))` | 構成部品を姿勢 rows・位置 t(mm) の近くに置く。拘束は合致で別に付ける。 |
| `mate(kind, e1, e2)` | 2 つの要素を合致させる。向きは現在の姿勢に近い側を採る。 |
| `mate_distance(comp, what, j, expr)` | 構成部品の基準平面 what を、アセンブリの既定の平面（軸 j に垂直）から式 expr の距離に合致させる。 |
| `place(path, rows=((1, 0, 0), (0, 1, 0), (0, 0, 1)), t=(0, 0, 0), distance=False)` | 軸に平行な姿勢の構成部品を、基準平面 3 枚との一致で拘束する。 |
| `sketch(base, plane=None)` | アセンブリのレイアウトスケッチ。plane を省くと既定の平面に描く。 |
| `keep_sketch(name)` | スケッチを閉じ，名前を付けてレイアウトスケッチとして残す． |
| `axis_x()` | X 軸（正面∩平面）の基準軸。構成部品の円形パターンの中心。 |
| `circular(comp, n, name)` | 構成部品を中心軸まわりに等配 n 個（構成部品の円形パターン）。 |
| `axis_of(axis='x')` | 基準平面 2 枚の交線の基準軸（x / y / z）。構成部品パターンの方向に使う。X 軸は axis_x と同じ軸。 |
| `linear(comp, n, pitch, name, axis='x')` | 構成部品を軸 axis（x / y / z）の + 方向へピッチ pitch で n 個に並べる（構成部品の直線パターン）。 |
| `driven(comp, host, feature, name)` | 構成部品を、相手の部品 host が持つパターン feature に従わせて並べる（パターン駆動構成部品パターン）。 |
| `mirror(comps, plane, name, opposite=(), files=None, folder=None)` | 構成部品を基準平面 plane で反対側へ写す（構成部品のミラー）。増えた構成部品のリストを返す。 |
| `leaves()` | 部品の構成部品をすべて返す（サブアセンブリの中も含む）。 |
| `show_only(keep=None)` | keep(名前) が真の部品だけを表示する。keep=None で全部を表示に戻す。組立の途中の状態を画像にするときに使う。 |
| `unconstrained()` | 完全に拘束されていない構成部品の名前。 |
| `interference()` | 干渉している部品対の一覧 [(名前1, 名前2, 体積 mm3)]。 |

## swkit.project

設計プロジェクトの共通処理。特定の製品に依らない。

| 関数 | 説明 |
| --- | --- |
| `shape_source(kit, part=True)` | 形を決める swkit のソース（core.py の該当部分と vendor.py）。part=True なら Asm も除く（部品のキャッシュ用）。 |
| `cached_part(fn)` | 部品を作るメソッドに付ける。作り方と、使った設計変数の値が前回と同じなら、保存済みのファイルを使い回す。 |

### _Pending

まだ作っていないサブアセンブリ（使い回せないと分かってから作る）．

| メソッド | 説明 |
| --- | --- |
| `__init__(path)` |  |

### Project



| メソッド | 説明 |
| --- | --- |
| `__init__(params, cad_root, labels=None, use_cache=True)` | params: 設計パラメータのモジュール。cad_root: 生成する CAD のルート。labels: 基準平面の式 -> 名前。 |
| `sw()` | SOLIDWORKS への接続．最初に使うときにつなぐ（入力が前回と同じで何もしない生成では，つなぐ時間もかけない）． |
| `restore()` | 生成中に変えた SOLIDWORKS の設定を戻す（つないでいなければ何もしない）．生成スクリプトの最後に呼ぶ． |
| `new_part()` | 新しい部品を作り，Part を返す． |
| `new_asm(path)` | 新しいアセンブリを作って path に保存し，Asm を返す． |
| `finish(part, path, mat, color=GREY, transparency=0.0, mass=None, **props)` | 材料・色・プロパティを設定して保存する。 |
| `vendor(src, dst, rows, origin, mat, mass, color=ORANGE, axis=False, **props)` | メーカー配布の 3D データを取り込み、原点と向きをそろえて既製品の部品として保存する。 |
| `existing(path, rho=None)` | 既にある部品ファイル（RAPiD Design で取り込んだ MISUMI 品など）を、作り直さずに既製品として登録する。 |
| `kit(path, fn, title=None)` | 組になった部品をサブアセンブリにまとめ、部品と同じ名前で置けるようにする。名前（ファイル名）を返す。 |
| `record(name, rows, t, unit, comp=None)` | 配置した 1 個の質量・体積・重心を控える。t は数値 mm。組（kit）は中の部品に展開して控える。 |
| `place(asm, name, rows=I3, t=(0, 0, 0), unit='', distance=False)` | 軸に平行な姿勢の部品を、アセンブリの基準平面 3 枚に一致させて拘束する。t は式。 |
| `ring_of(asm, name, x, pcd, n, unit, label)` | X 軸まわりの PCD 上の 1 個を合致で拘束し、構成部品の円形パターンで n 個にする。 |
| `row_of(asm, name, t, pitch, n, unit, label, rows=I3)` | 位置 t の 1 個を合致で拘束し、構成部品の直線パターンで X の + 方向へ n 個に並べる。 |
| `group_of(asm, items, pitch, n, label, axis='x', distance=False)` | 組になった部品をまとめて，構成部品の直線パターンで軸 axis の + 方向へ n 組に並べる。 |
| `follow_of(asm, items, host, feature, label, distance=False)` | 組になった部品を、相手の部品 host のパターン feature に従わせて並べる（パターン駆動構成部品パターン）。 |
| `circle_of(asm, items, n, label, distance=False)` | 組になった部品をまとめて，構成部品の円形パターンで X 軸まわりに n 組に等配する。 |
| `mirror_of(asm, comps, plane, label, opposite=(), files=None)` | 置いた構成部品を基準平面 plane で反対側へ写す（構成部品のミラー）。増えた構成部品のリストを返す。 |
| `comps(top, unit, name, first_only=False)` | トップアセンブリから見た構成部品（サブアセンブリ unit の中の部品 name）。 |
| `shared_hole(base, w, pts, size, name, targets, depth, from_pos=True)` | 相手部品と共締めする穴の宣言。build() がトップアセンブリの穴フィーチャとして開け、加工部品へ反映する。 |
| `build(top_path, units, holes=(), layout=None, title=None, out_dir=None, image_dir=None, prefix='asm')` | アセンブリから設計する手順をまとめて実行する。 |
| `top_extras(top, reuse=False)` | ユニットに入らない配置（既存のアセンブリ、組、トップに直接置く部品）。設計ごとに上書きする。 |
| `outputs(top, subs, out_dir, image_dir, step_path, prefix)` | 拘束状態・干渉・質量・画像・STEP を出力する。subs: {名前: Asm}。 |
| `cached_out(group, fn, files, folders=('',), extra='')` | 図などの出力を控える。見せる部品のファイル（cad/ の下の folders で始まるもの）・トップアセンブリの構成・ |

## swkit.vendor

メーカー配布の 3D データ（STEP / IGES / SLDPRT）を調べて、既製品の部品として取り込む。

| 関数 | 説明 |
| --- | --- |
| `load(sw, path)` | STEP / IGES / SLDPRT を開いて文書を返す。 |
| `bodies(doc)` | ソリッドとサーフェスの全ボディ。 |
| `bbox(doc)` | 全ボディを囲む箱 (min xyz, max xyz) mm。 |
| `cylinders(doc, min_r=1.0)` | 円筒面の (半径 mm, 軸上の点 mm, 軸方向) を面積の大きい順に返す。 |
| `planes(doc, axis, tol=0.001)` | 法線が axis（0/1/2）に平行な平面の、軸方向の位置 mm → 面積 mm2。 |
| `align(doc, rows, origin)` | ボディを動かして、部品の原点と向きを決まった形にそろえる。 |
| `main()` |  |

## swkit.rapid

MISUMI RAPiD Design（SOLIDWORKS アドイン）から、型番を指定して部品モデルを取り込む。

| 関数 | 説明 |
| --- | --- |
| `design_spec()` | 「設計画面」に出ている型番。仕様が決まっていなければ None。 |
| `save_with_spec(dest, prefix='MISUMI', timeout=120.0)` | 「設計画面」の「型番付き保存」で、開いている RAPiD Design のモデルを dest/<prefix>_<型番>.SLDPRT に保存する。保存したパスを返す。 |
| `fetch_one(spec, dest, prefix='MISUMI')` | 型番 spec のモデルを取り込み、「型番付き保存」で dest/<prefix>_<型番>.SLDPRT に保存する。(プロパティの辞書, 保存したパス) を返す。 |
| `fetch(specs, dest)` | 型番のリストを取り込む。保存先に既にある型番は飛ばす。結果は dest/MISUMI_parts.csv に追記・更新する。 |

## swkit.meviy

meviy（ミスミの加工品の見積りサービス）に加工品を入れ，作れるかどうかと見積りを読み取る．

| 関数 | 説明 |
| --- | --- |
| `wait(page, cond, what, timeout_s=60, step_ms=250)` | cond() が真になるまで待つ．固定の待ち時間を置かず，状態が変わりしだい先へ進む．時間切れなら False． |
| `lines(page)` | 画面の文字を行ごとに返す． |
| `visible(loc)` |  |
| `press(page, label)` | 見積りのためのボタンを押す．押してよいボタンは ALLOWED だけ． |
| `open_browser(p, headless=False)` | インストール済みの Chrome を専用のプロファイルで開く． |
| `logged_in(page)` |  |
| `start(p)` | ブラウザを開き，マイページが使える状態になるまで待つ．ログインが切れていれば止める． |
| `login()` | ブラウザを開き，人がログインを終えるまで待つ（最長 15 分）． |
| `hide_overlays(page)` | 一覧の上にかぶさる小窓（アップロード完了の一覧，案内）を隠す．行の操作をふさぐため． |
| `folder_label(page, name)` | 左のフォルダ一覧にある name の行（同じ名前が複数あれば 1 つ目）． |
| `settled(page, selector, what, timeout_s=15, allow_empty=False)` | selector に当たる要素の数が 1 秒変わらなくなるまで待つ．一覧は少しずつ出るので，出そろう前に数えない． |
| `folders_loaded(page)` | 左のフォルダ一覧が出そろうまで待つ．出る前に「無い」と判断すると，同じ名前のフォルダを作ってしまう． |
| `segments(path)` | 「親/子/孫」の道筋をフォルダ名の並びにする． |
| `tree_label(page, name, after=None)` | 左のフォルダ一覧で name の行を返す（無ければ None）．after を与えると，その行より下にある最初の name を返す． |
| `child_rows(page, name)` | 今いるフォルダの一覧で，名前が name の行の数．フォルダの中だけを見るので，ほかの階層の同じ名前と取り違えない． |
| `goto_top(page)` | マイページの直下へ戻る．道筋は毎回上からたどる（今いる場所に左右されない）． |
| `ensure_folder(page, name)` | フォルダが無ければ作る．マイページの直下には部品を置かない． |
| `enter_folder(page, name, expect_rows=True)` | フォルダに入り，一覧が出るまで待つ．name は「親/子」の道筋でもよい（マイページの直下から順に開く）． |
| `row_of(page, file_name)` |  |
| `has_viewer_link(page, file_name)` |  |
| `upload(page, folder, files)` | フォルダに入り，まだ無い部品ファイルをアップロードして，一覧に出そろうまで待つ． |
| `set_method(page, file_name, method)` | 一覧で加工方法を合わせる．形状の認識が終わるのは待たない（あとでまとめて待つ）． |
| `viewer_ready(page)` |  |
| `close_notice(page)` | ビューアを開いたときの小窓を閉じ，先へ進めない理由があればそれを返す（無ければ空）． |
| `set_method_in_viewer(page, method)` | ビューアの加工方法を合わせる．変えたら，形状の認識が終わって品名が出直すまで待つ． |
| `set_material(page, tab, material, surface_word)` | 材質と表面処理を選ぶ．選べた表面処理の名前を返す（選べなければ None）． |
| `quote_state(page)` | 見積りの進み具合．'金額' / '対象外' / '不可' / '確定待ち' / '開始待ち' / '計算中'． |
| `cautions_of(t)` | 画面の文字から注意事項の欄を抜き出す． |
| `parse(t)` | 画面の文字から 型番・単価（1 個）・出荷日・状態 を拾う． |
| `prices_of(t)` | 画面の文字から，金額をすべて拾う．納期ごとの単価（特急・標準・長納期）と，数量ごとの単価． |
| `at_quantity(prices, qty)` | 数量 qty のときの単価・出荷日・小計を，数量スライド割引の表から求める．表の範囲を超える数量は None． |
| `quote(page, ctx, folder, plan, out, details=False)` | 計画の部品に加工方法と材質を設定し，見積りを読む．結果の一覧を返す． |
| `caution_details(page, out=None, stem='')` | 開いているビューアで，注意事項を 1 件ずつ開いて説明の文を読む．[(見出し, 説明)] を返す． |
| `requirements(found)` | 注意事項の説明から「どの寸法を，いまの値から，いくつ以上にするか」を抜き出す． |
| `check(page, ctx, folder, row, file, name, out)` | 1 部品を名前 name でアップロードし，見積りと注意事項の詳細を読む．形を直しながら繰り返し確かめるための 1 回分． |
| `read_cautions(page, folder, file_name, out, stem)` | 部品の注意事項を 1 件ずつ開いて，説明の文と画面を残す． |
| `read_plan(path, only=())` |  |
| `save(path, results, partial)` |  |
| `main(argv=None)` | コマンドラインの入口． |

### Waits

待った場所と秒数の記録．遅い場所を見つけるために，最後に表にする．

| メソッド | 説明 |
| --- | --- |
| `add(what, dt, ok)` |  |
| `report()` |  |

## swkit.docgen

Markdown の原稿から、顧客へ提出できる体裁の文書（Word と PDF）を作る。

| 関数 | 説明 |
| --- | --- |
| `parse(path)` | 原稿を文書情報と本文に分ける． |
| `build(src)` | 原稿から Word 文書を作り，保存先のパスを返す．文書管理台帳があれば照合と更新を行う． |
| `to_pdf(docx)` | Word で開いて目次とページ番号を計算し、docx を保存し直して PDF を書き出す。 |
| `main()` | コマンドラインから Word と PDF を生成する． |

### Register

文書管理台帳。文書番号は台帳に登録してから使う。発行（docx・PDF の生成）のたびに版・発行日・提出物を書き戻す。

| メソッド | 説明 |
| --- | --- |
| `__init__(path)` | 文書管理台帳を読む． |
| `find(src)` | 原稿の上位フォルダから文書管理台帳を探す．無ければ None． |
| `row(number)` | 文書番号の行を返す． |
| `check(meta, src)` | 原稿の文書番号・名称・版を台帳と照合し，合わなければ中止する． |
| `issued(meta, src, out)` | 発行した版・発行日・状態・提出物の場所を台帳に書き戻す． |

## swkit.audit

モデルの中の「使われていない基準平面」と「無駄なスケッチ」を数える（点検用）。何も変更しない。

| 関数 | 説明 |
| --- | --- |
| `audit(sw, path)` | 1つの文書の基準平面とスケッチを数え，使われていないものを返す． |
| `main()` | コマンドラインから点検を実行する． |

## swkit.survey

人が作ったモデルの作り方を調べる（読み取り専用．何も保存しない）．

| 関数 | 説明 |
| --- | --- |
| `read_model(doc, path)` | 部品かアセンブリを 1 つ読む． |
| `read_drawing(doc)` | 図面のシート・ビュー・図枠の欄を読む． |
| `main()` |  |

### Survey



| メソッド | 説明 |
| --- | --- |
| `__init__(root, skip=())` |  |
| `run(targets)` |  |
| `summary()` |  |

## swkit.views

手で設計したアセンブリ・部品の図を書き出す（読み取り専用で開き，保存しない）．

| 関数 | 説明 |
| --- | --- |
| `crop(path, pad=24, level=185)` | 背景のグラデーションより暗い画素の範囲に切る． |
| `components(root, names=None)` | 構成部品を返す．names を渡すと，サブアセンブリの中は names のどれかが「親-1/子」で中を指すときだけたどる． |
| `busy(app)` | 連続した API 呼び出しの間，CommandInProgress を真にする． |
| `ink_box(path, level=185)` | 背景より暗い画素の範囲（left, top, right, bottom）． |
| `side_by_side(paths, labels, out, factors=None, gap=40, font_size=28)` | 余白を切った図を，factors の比で縮めて横に並べ，上に名前を入れる． |
| `compare(cam, models, views, out_dir, name, tmp=None)` | 軸の向きが同じモデル（生成したものと，人が作り直したものなど）を，同じ向き・同じ倍率で撮って並べる． |
| `main()` |  |

### Camera

SOLIDWORKS につないで図を撮る．同じ文書の図はまとめて 1 回開いて撮る．

| メソッド | 説明 |
| --- | --- |
| `__init__(app=None)` |  |
| `tree(path, depth=None)` | 構成部品の名前を木の形で返す（行のリスト）． |
| `bounds(path, hide=())` | 隠す部品を除いた，見えている部品の範囲 (lo, hi)（m，アセンブリの座標）． |
| `shoot(path, shots, hide=(), focus=(), zoomout=1, fit_shown=False, trim=True)` | shots: [(向き, 出力のパス)]．書き出したパスのリストを返す． |
| `run(jobs, out_dir, want=(), base=None)` | jobs: [{"asm", "shots", "hide", "focus", "zoomout"}]．出力は out_dir/<名前>.png． |

## swkit.compare

2 つの設計（生成したものと，人が作り直したものなど）を同じ物差しで測って比べる（読み取り専用．何も保存しない）．

| 関数 | 説明 |
| --- | --- |
| `load_cache(path)` | measure の控え（部品ファイルの印 -> 値）を読む．無ければ空． |
| `save_cache(path, cache)` |  |
| `measure(cam, path, hide=(), purchased=('00_既製品',), leaf=(), cache=None)` | アセンブリを測る． |
| `outside(m, tol=2.0, shell=None)` | 外装の外形の箱から tol mm 以上はみ出す部品．(外装, [部品])． |
| `summary(m)` | 測った結果から比べる数を出す． |
| `report(ms, labels, out)` | compare.md と compare.json を書く． |
| `main()` |  |

## swkit.review

設計を規則で監査する（読み取り専用．何も保存しない）．

| 関数 | 説明 |
| --- | --- |
| `stand_in(i)` | 基板やハーネスの代わりに置いた外形だけの部品（加工しない）． |
| `rules(m, root=None, shell=None)` | 規則ごとの判定 [(番号, 観点, 判定, 内容)]． |
| `report(results, labels, out)` | review.md と review.json を書く． |
| `main()` |  |

## swkit.cli

swkit のコマンド。

| 関数 | 説明 |
| --- | --- |
| `installed_solidworks()` | 入っている SOLIDWORKS の一覧 [(COM 名, 年, 実行ファイル)]。新しい順。 |
| `find_templates(exe)` | SOLIDWORKS の既定の場所から部品・アセンブリのテンプレートを探す。見つからなければ空文字。 |
| `load_config()` | PC ごとの設定ファイルを読む． |
| `doctor()` | 環境を点検して結果を表示する．問題が無ければ 0 を返す． |
| `install_skill()` | 設計者スキルを利用者のスキルフォルダへ入れる． |
| `setup()` | 設定ファイルを作り，設計者スキルを入れ，環境を点検する． |
| `new(name, where='.', code=None, into=False)` | プロジェクトの骨組みを作る。code は文書番号の先頭に付ける英数字（例: UWD01）。 |
| `main(argv=None)` | コマンドを解釈して実行する． |

## swkit.config

PC ごとに違う設定。設定ファイルと環境変数で上書きできる。
