/**
 * ベーランズ 月別成績ビューア (Google Apps Script / ウェブアプリ)
 *
 * plot_monthly_ops.py が出力した年別 HTML
 *   monthly_ops_2025.html / monthly_ops_2026.html
 * を、年タブで切り替えて表示する。
 *
 * ■ GAS プロジェクトに置くファイル
 *   - コード.gs          … このファイル
 *   - index.html         … 年タブ + 差し替え JS
 *   - monthly_ops_2025.html / monthly_ops_2026.html
 *       … plot_monthly_ops.py の出力をそのまま貼り付けた HTML ファイル
 *
 * ■ 切替の仕組み
 *   HtmlService は googleusercontent.com の IFRAME サンドボックス内で動くため、
 *   ページ内リンク (?year=2025) だとサンドボックスのドメインに飛んでしまい doGet に届かない。
 *   そこで google.script.run で getGraph(year) を呼び、グラフ HTML 文字列だけを
 *   受け取って差し替える (ページ遷移しない) 方式にしている。
 */

// 表示を許可する年 (ここに追加すればタブを増やせる。対応する HTML ファイルも要追加)
var ALLOWED_YEARS = ['2025', '2026'];
var DEFAULT_YEAR = '2026';


// メイン: 最初の表示 (URL ?year=YYYY を見る。無ければ DEFAULT_YEAR)
function doGet(e) {
  var year = pickYear(e && e.parameter ? e.parameter.year : null);
  var t = HtmlService.createTemplateFromFile('index');
  t.initialYear = year;
  t.initialGraph = getGraph(year);
  return t.evaluate()
    .setTitle('ベーランズ 月別成績')
    .addMetaTag('viewport', 'width=device-width, initial-scale=1')
    .setXFrameOptionsMode(HtmlService.XFrameOptionsMode.ALLOWALL);
}


// 年を検証 (許可外・未指定は DEFAULT_YEAR に丸める)
function pickYear(y) {
  y = y ? String(y) : DEFAULT_YEAR;
  return ALLOWED_YEARS.indexOf(y) === -1 ? DEFAULT_YEAR : y;
}


// クライアント (index.html) から google.script.run で呼ばれる:
// 指定年のグラフ HTML (monthly_ops_<year>.html の中身) を文字列で返す
function getGraph(year) {
  year = pickYear(year);
  return HtmlService.createHtmlOutputFromFile('monthly_ops_' + year).getContent();
}
