# GAS で月別成績グラフを公開する

`plot_monthly_ops.py` が出力した年別 HTML（`monthly_ops_2025.html` /
`monthly_ops_2026.html`）を、**年タブで切り替えられるウェブアプリ**として
Google Apps Script (GAS) で公開するためのサンプルです。

## このフォルダのファイル

| ファイル | GAS 上での役割 |
|---------|---------------|
| `コード.gs` | サーバー側。`doGet`（初期表示）と `getGraph(year)`（年別HTMLを返す） |
| `index.html` | 画面。年タブ + `google.script.run` で中身を差し替えるJS |

※ グラフ本体 `monthly_ops_2025.html` / `monthly_ops_2026.html` は
`../output/` に生成されたものを使います（下記手順でコピペ）。

## セットアップ手順

### 1. グラフHTMLを用意

```bash
cd study/teams-stats-extractor
./.venv/bin/python fetch_games.py --years 2026 --output output/games_2026.csv
./.venv/bin/python fetch_games.py --years 2025 --output output/games_2025.csv
./.venv/bin/python plot_monthly_ops.py --input output/games_2026.csv --min-pa 20 --label 2026 --format html
./.venv/bin/python plot_monthly_ops.py --input output/games_2025.csv --min-pa 20 --label 2025 --format html
# → output/monthly_ops_2026.html, output/monthly_ops_2025.html
```

### 2. GAS プロジェクトにファイルを作る

[script.google.com](https://script.google.com/) で新規プロジェクトを作り、
以下の **4つのファイル** を用意する（左の「＋」から作成）：

| GAS のファイル名 | 中身 |
|-----------------|------|
| `コード.gs`（既定の `コード.gs` を編集） | このフォルダの `コード.gs` を貼り付け |
| `index`（HTML） | このフォルダの `index.html` を貼り付け |
| `monthly_ops_2026`（HTML） | `output/monthly_ops_2026.html` の中身を貼り付け |
| `monthly_ops_2025`（HTML） | `output/monthly_ops_2025.html` の中身を貼り付け |

> HTML ファイルを追加するときは「＋ → HTML」。拡張子 `.html` は自動で付くので、
> 名前は `index` / `monthly_ops_2026` / `monthly_ops_2025` と入力する。

### 3. デプロイ

1. 右上「**デプロイ**」→「**新しいデプロイ**」
2. 種類（歯車⚙）→「**ウェブアプリ**」
3. 「次のユーザーとして実行」= **自分**、「アクセスできるユーザー」= **全員**
4. 「デプロイ」→ 発行された `https://script.google.com/macros/s/……/exec` を開く

コードを修正したら「**デプロイを管理 → 編集(鉛筆) → バージョン: 新バージョン → デプロイ**」で更新する。

## 使い方

- 開くと **2026** が表示される（デフォルト）。タブで **2025 / 2026** を切り替え。
- URL に `?year=2025` を付けると最初から2025で開く：
  ```
  https://script.google.com/macros/s/……/exec?year=2025
  ```

## 年を増やしたいとき

1. `plot_monthly_ops.py` で対象年のHTMLを生成（例 `--label 2024`）
2. GAS に `monthly_ops_2024`（HTML）を追加して中身を貼る
3. `コード.gs` の `ALLOWED_YEARS` に `'2024'` を追加
4. `index.html` の `.tabs` にボタンを1つ追加（`onclick="switchYear('2024')"`）
5. 再デプロイ

## つまずきポイント

- **年タブを押すと `googleusercontent.com/...` にリダイレクトされて動かない**
  → ページ内リンク（`?year=`）で遷移する実装だと、HtmlService の IFRAME
     サンドボックスのドメインに飛んでしまう。本サンプルは `google.script.run` で
     中身だけ差し替えるので、この問題を回避している。
- **自分で開くと「現在、ファイルを開くことができません」**
  → ブラウザに複数の Google アカウントでログインしていて、URL に `/u/1/`
     （2番目のアカウント）が付くのが原因。**シークレットウィンドウ**で所有者
     アカウントだけで開くか、そのアカウントをブラウザのデフォルト（1番目）にする。
     「アクセス：全員」で公開していれば、**第三者は問題なく閲覧できる**。
- **グラフが真っ白**
  → 差し替えた HTML 内の `<script>` は `innerHTML` では実行されない。本サンプルの
     `runScripts()` が `<script>` を作り直して実行することで Plotly を再描画している。
