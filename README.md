# teams-stats-extractor

[teams.one](https://teams.one/)（草野球チーム成績管理サービス）の成績データを抽出・可視化するツール群です。

teams.one 上で「個人の歴年成績一覧」が見られなくなってしまったため、
各年の成績を横断的に取得して、選手ごとの年度別＋通算の成績表を再構築します。

## 収録スクリプト

| スクリプト | 役割 | 出力 |
|-----------|------|------|
| `teams_stats.py` | **指定選手の各年度成績＋通算成績**を抽出 | CSV / PDF |
| `fetch_games.py` | **全試合・全選手の打者成績**（1行=1選手×1試合）を一括取得 | CSV |
| `plot_monthly_ops.py` | `fetch_games.py` の CSV から**月別の出塁率 / OPS グラフ**を描画（HTML はホバーで選手名・成績表示） | PNG / HTML / CSV |


以下はまず `teams_stats.py`（年度別＋通算）の説明です。試合単位の取得と月別グラフは
[「試合単位の取得と月別 OPS グラフ」](#試合単位の取得と月別-ops-グラフ) を参照してください。


## 特徴

- 選手をリスト指定して、その選手だけを抽出
- **打者のみ / 投手のみ / 両方** をオプションで切り替え
- 各年度（例: 2016〜2026）＋**通算成績**を1つの表にまとめる
- **CSV**（Excel でそのまま開ける UTF-8 BOM 付き）と **PDF**（日本語対応・通算行ハイライト）を出力
- データ取得・HTML パースは **Python 標準ライブラリのみ**（PDF 出力時のみ `reportlab` が必要）
- サーバー負荷に配慮し、リクエスト間にウェイトを挿入

## 動作要件

- Python 3.10 以上
- PDF 出力を使う場合のみ `reportlab`（CSV だけなら追加インストール不要）
- PDF の日本語表示には macOS 標準フォント（`Arial Unicode.ttf` 等）を使用

## セットアップ

CSV だけ使う場合は追加インストール不要です。PDF も使う場合は仮想環境に `reportlab` を入れます。

```bash
cd study/teams-stats-extractor

# PDF 出力を使う場合のみ (推奨: venv)
python3 -m venv .venv
./.venv/bin/python -m pip install -r requirements.txt
```

## 使い方

```bash
# まずは全選手の背番号・名前一覧を確認 (抽出せず一覧表示のみ)
./.venv/bin/python teams_stats.py --list

# 打者・投手の両方、2016〜2026 + 通算、CSV と PDF を出力
./.venv/bin/python teams_stats.py \
    --team baserunnings \
    --players "山本克志,杉山卓人" \
    --mode both \
    --years 2016-2026 \
    --format csv,pdf

# 背番号で抽出 (カンマ区切り)。名前との併用も可
./.venv/bin/python teams_stats.py --numbers "13,2" --mode batter

# 選手をファイルから読み込む (1行1名)
./.venv/bin/python teams_stats.py --players-file players.txt

# 打者だけ・CSV だけ (reportlab 不要なので通常の python3 でも可)
python3 teams_stats.py --players "棚橋佑太" --mode batter --format csv
```

### オプション一覧

| オプション | 既定値 | 説明 |
|-----------|--------|------|
| `--team` | `baserunnings` | チーム識別子（URL の `/teams/<ここ>/stats/...`） |
| `--players` | なし | 選手名（カンマ区切り） |
| `--players-file` | なし | 選手名リストのファイル（1行1名、`#` はコメント） |
| `--numbers` | なし | 背番号（カンマ区切り。例: `10,21,2`）。`05` と `5` は同一視 |
| `--list` | - | 全選手の背番号・名前一覧を表示して終了（抽出はしない） |
| `--mode` | `both` | `batter` / `pitcher` / `both` |
| `--years` | `2016-2026` | 対象年度。`2016-2026` の範囲指定や `2018,2020` の列挙が可能 |
| `--format` | `csv,pdf` | 出力形式。`csv` / `pdf` のカンマ区切り |
| `--output-dir` | `output` | 出力先ディレクトリ |
| `--sleep` | `1.5` | リクエスト間の待機秒数（サーバー負荷対策） |

`--players` / `--players-file` / `--numbers` は**いずれか、または併用**で指定できます。
選手名はテーブル上の名前と**部分一致**すればマッチします（表記ゆれ対策）。
背番号で指定した場合、出力ファイル名には実際の選手名が使われます（例: 背番号 `13` → `磯野悠太郎_打者.csv`）。
どの背番号が誰かは `--list` で確認できます。


## 出力

`output/` 配下に以下が生成されます（`--output-dir` で変更可）。

- `<選手名>_打者.csv` … 打者の年度別＋通算成績
- `<選手名>_投手.csv` … 投手の年度別＋通算成績
- `<選手名>.pdf` … 打者・投手をまとめた成績表（通算行を黄色でハイライト）

### CSV の例

```
年度,試合数,打率,打席,打数,安打,本塁打,打点,得点,盗塁,出塁率,長打率,...
2019,30,.319,97,69,22,5,26,0,0,.473,.681,...
2020,39,.261,123,92,24,6,27,0,2,.410,.489,...
通算,382,.323,1177,937,303,73,302,178,8,.444,.677,...
```

## 仕組み

teams.one の成績ページは、URL クエリ `?search_result[game_date]=<年>` で年度を切り替えられます。
本ツールは各年度と通算（年度指定なし）を順に取得し、HTML テーブルをパースして、
指定選手の行だけを抜き出して整形します。

## 注意事項

- 本ツールは個人的なデータ整理を目的としています。取得先サーバーに過度な負荷をかけないよう、
  `--sleep` の値は必要以上に小さくしないでください。
- 取得したデータの取り扱いは、teams.one の利用規約に従ってください。


---

## 試合単位の取得と月別 OPS グラフ

選手の**調子の推移**を月別に見るためのワークフローです。2 つのスクリプトを順に使います。

```
fetch_games.py   ──(games.csv)──▶   plot_monthly_ops.py   ──▶  月別 OBP/OPS グラフ (PNG)
 全試合の生成績を取得                 月ごとに合算して指標を計算
```

### セットアップ（グラフ描画に matplotlib が必要）

```bash
cd study/teams-stats-extractor
python3 -m venv .venv                      # 未作成なら
./.venv/bin/python -m pip install -r requirements.txt
```

### ① `fetch_games.py` — 全試合・全選手の打者成績を CSV 化

試合一覧を全ページ巡回し、各試合の打者成績を「**1 行 = 1 選手 × 1 試合**」の生カウントで保存します。

```bash
# 2026 シーズンの全試合を output/games.csv に保存
./.venv/bin/python fetch_games.py --years 2026 --output output/games.csv

# 複数年（範囲指定も可）
./.venv/bin/python fetch_games.py --years 2024-2026 --output output/games.csv
```

| オプション | 既定値 | 説明 |
|-----------|--------|------|
| `--team` | `baserunnings` | チーム識別子 |
| `--years` | `2026` | 対象年度。`2025,2026` や `2024-2026` |
| `--output` | `output/games.csv` | 出力 CSV ファイル（`output/` 配下に集約） |
| `--sleep` | `1.5` | リクエスト間の待機秒数 |


出力 CSV の列（生カウント。計算はしない）:

```
game_id, 日付, 年, 月, 背番号, 選手名, 打席, 打数, 安打, 本, 打点, 得点, 盗塁,
二塁打, 三塁打, ..., 三振, 四球, 死球, 犠打, 犠飛, 併殺打, ...
```

### ② `plot_monthly_ops.py` — 月別 出塁率 / OPS グラフを描画

`games.csv` を読み、選手 × 年月ごとに**生カウントを合算してから**指標を計算します
（月別打率をそのまま平均するのは誤りなので、必ず生カウントを足してから比率化）。
合計打席（`--min-pa`）または合計試合数（`--min-games`）が閾値以上の選手を抽出し、
**1 枚に「上段: 月別 出塁率」「下段: 月別 OPS」**の 2 グラフを重ねて描画します。

出力は **PNG（静止画）と HTML（インタラクティブ）** を選べます（既定は両方）。
**HTML 版は折れ線の点にマウスを乗せると選手名と成績（打席・安打・塁打・四球・本塁打・
出塁率・長打率・OPS）がツールチップ表示**されます。また：

- **チーム平均**の線（黒い太破線・ダイヤ形マーカー）を出塁率・OPS 両方に描画します。
  これはその月に出場した**全選手の生カウントを合算**して算出したチーム全体の値です
  （個々の選手の平均ではありません）。
- **スマホ対応の独自凡例パネル**をグラフ横に配置。各選手の行に、色スウォッチ＋選手名＋
  2つのボタン（**「表示 ON/OFF」**＝その選手を出す/隠す、**「単独 ON/OFF」**＝その選手＋
  チーム平均だけを表示）を並べています。**タップだけで操作**できるのでスマホでも扱いやすく、
  Plotly のダブルクリック操作は不要です（単独表示中でもチーム平均は残ります）。
- **「全員表示 (リセット)」ボタン**で、いつでも全選手表示に戻せます。
- **X 軸ラベルに月別のチーム試合数を併記**します（例 `2026-06` の下に `(3試合)`）。
  少試合の月＝サンプルが少なくブレやすい、という判断材料になります。
- HTML は `<base target="_top">` 等を含み、**Google Apps Script (HtmlService) での埋め込み表示**にも対応します。



```bash
# 合計 30 打席以上の選手を対象に PNG + HTML を出力（既定）
./.venv/bin/python plot_monthly_ops.py --input games.csv --min-pa 30

# HTML だけ（ホバーで選手名を見たい用途）
./.venv/bin/python plot_monthly_ops.py --input games.csv --min-pa 30 --format html

# 試合数で絞る場合
./.venv/bin/python plot_monthly_ops.py --input games.csv --min-games 5

# 年ごとに別ファイルで出力（--label でファイル名にラベルを付与）
./.venv/bin/python plot_monthly_ops.py --input output/games_2026.csv --min-pa 20 --label 2026 --format html
./.venv/bin/python plot_monthly_ops.py --input output/games_2025.csv --min-pa 20 --label 2025 --format html
# → output/monthly_ops_2026.html, output/monthly_ops_2025.html
```


| オプション | 既定値 | 説明 |
|-----------|--------|------|
| `--input` | `games.csv` | `fetch_games.py` が出力した CSV |
| `--min-pa` | `30`（既定時） | 合計打席の下限。これ以上の選手を抽出 |
| `--min-games` | なし | 合計試合数の下限。`--min-pa` と併用可 |
| `--output-dir` | `output` | 出力先ディレクトリ |
| `--output` | `<output-dir>/monthly_ops.png` | PNG グラフのパス |
| `--format` | `png,html` | 出力形式（`png` / `html` のカンマ区切り。`html` はホバー対応） |
| `--label` | なし | 出力名に付与するラベル（例 `2026` → `monthly_ops_2026.html`）。年別に分ける時に便利 |

出力（`--label` 指定時は `_<ラベル>` が付く）:

- `output/monthly_ops.png` … 月別 出塁率 / OPS の折れ線グラフ（選手ごとに色分け＋チーム平均・静止画）
- `output/monthly_ops.html` … 同上のインタラクティブ版（**ホバーで選手名・成績を表示**。ブラウザで開くだけ）
- `output/monthly_stats.csv` … 月別集計（`選手名, 年月, 試合数, 打席, 打数, 安打, 出塁率, 長打率, OPS`）

### 年別ワークフローの例（2025 / 2026 をそれぞれ 20 打席以上で）

```bash
# 1. 年ごとに試合データを取得
./.venv/bin/python fetch_games.py --years 2026 --output output/games_2026.csv
./.venv/bin/python fetch_games.py --years 2025 --output output/games_2025.csv

# 2. それぞれ 20 打席以上でグラフ化（別ファイル）
./.venv/bin/python plot_monthly_ops.py --input output/games_2026.csv --min-pa 20 --label 2026 --format html
./.venv/bin/python plot_monthly_ops.py --input output/games_2025.csv --min-pa 20 --label 2025 --format html
```




### 指標の定義

- **出塁率 (OBP)** = (安打 + 四球 + 死球) / (打数 + 四球 + 死球 + 犠飛)
- **塁打** = 単打 + 2×二塁打 + 3×三塁打 + 4×本塁打
- **長打率 (SLG)** = 塁打 / 打数
- **OPS** = OBP + SLG

