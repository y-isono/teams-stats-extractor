#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""teams.one 成績抽出ツール.

teams.one (草野球チーム成績管理サービス) の打者/投手成績ページから、
指定した選手の各年度成績と通算成績を抽出し、CSV / PDF に出力する。

使い方の例:
    python3 teams_stats.py \
        --team baserunnings \
        --players "山本克志,杉山卓人" \
        --mode both \
        --years 2016-2026 \
        --format csv,pdf

    # 選手をファイルから読む場合 (1行1名)
    python3 teams_stats.py --team baserunnings --players-file players.txt

依存:
    - 取得/パース: 標準ライブラリのみ (urllib, html.parser)
    - PDF 出力: reportlab (未インストール時は CSV のみ出力し警告)
"""

from __future__ import annotations

import argparse
import csv
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from html.parser import HTMLParser

BASE_URL = "https://teams.one/teams/{team}/stats/{kind}"
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) teams-stats-extractor"

# 年度を空にすると全期間(通算)が返る。通算はこのキーで表す。
CAREER_KEY = "通算"

# 日本語対応フォント候補 (macOS)
FONT_CANDIDATES = [
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
]


# --------------------------------------------------------------------------- #
# HTML テーブルパーサ
# --------------------------------------------------------------------------- #
class StatsTableParser(HTMLParser):
    """teams.one の成績テーブル (最初の <table>) をパースする.

    背番号セルは <td class="playerName" sort_attr="10">10 棚橋佑太</td> の形式。
    ヘッダは <th><p class="stats_title">打率</p></th> の形式。
    """

    def __init__(self) -> None:
        super().__init__()
        self._in_table = False
        self._table_done = False
        self._in_thead = False
        self._in_row = False
        self._in_cell = False
        self._cur_cell_parts: list[str] = []
        self._cur_row: list[str] = []
        self._is_player_cell = False

        self.headers: list[str] = []
        self.rows: list[list[str]] = []  # 各行: [選手セル, 数値...]

    def handle_starttag(self, tag, attrs):  # noqa: D102
        if self._table_done:
            return
        attrd = dict(attrs)
        if tag == "table" and not self._in_table:
            self._in_table = True
        elif not self._in_table:
            return
        elif tag == "thead":
            self._in_thead = True
        elif tag == "tr":
            self._in_row = True
            self._cur_row = []
        elif tag in ("td", "th"):
            self._in_cell = True
            self._cur_cell_parts = []
            cls = attrd.get("class", "") or ""
            self._is_player_cell = "playerName" in cls

    def handle_endtag(self, tag):  # noqa: D102
        if self._table_done or not self._in_table:
            return
        if tag == "thead":
            self._in_thead = False
        elif tag in ("td", "th"):
            text = "".join(self._cur_cell_parts)
            text = re.sub(r"\s+", " ", text).strip()
            if self._in_thead:
                if text:
                    self.headers.append(text)
            else:
                self._cur_row.append(text)
            self._in_cell = False
            self._is_player_cell = False
        elif tag == "tr":
            if self._in_row and not self._in_thead and self._cur_row:
                # 選手行のみ (最初のセルに名前がある) を採用
                self.rows.append(self._cur_row)
            self._in_row = False
        elif tag == "table":
            # 最初のテーブルだけ処理する
            self._in_table = False
            self._table_done = True

    def handle_data(self, data):  # noqa: D102
        if self._in_cell:
            self._cur_cell_parts.append(data)


def parse_stats_table(html: str) -> tuple[list[str], list[list[str]]]:
    """HTML から (ヘッダ, 行リスト) を返す."""
    p = StatsTableParser()
    p.feed(html)
    return p.headers, p.rows


def split_player_cell(cell: str) -> tuple[str, str]:
    """"10 棚橋佑太" -> ("10", "棚橋佑太"). 背番号なしにも対応."""
    m = re.match(r"^\s*(\d+)\s+(.*)$", cell)
    if m:
        return m.group(1), m.group(2).strip()
    return "", cell.strip()


# --------------------------------------------------------------------------- #
# データ取得
# --------------------------------------------------------------------------- #
def fetch(team: str, kind: str, year: str | None, unreached: bool = True) -> str:
    """指定チーム/種別/年度の成績ページ HTML を取得する.

    kind: "batters_table" | "pitchers_table"
    year: "2020" など。None または "" で通算(全期間)。
    """
    url = BASE_URL.format(team=team, kind=kind)
    params: dict[str, str] = {}
    if year:
        params["search_result[game_date]"] = year
    if unreached:
        params["search_result[unreached]"] = "1"
    if params:
        url = url + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read()
    return raw.decode("utf-8", errors="replace")


# --------------------------------------------------------------------------- #
# 成績の収集
# --------------------------------------------------------------------------- #
KIND_MAP = {
    "batter": ("batters_table", "打者"),
    "pitcher": ("pitchers_table", "投手"),
}


def _norm_number(number: str) -> str:
    """背番号を正規化する ("05" -> "5")。数値でなければそのまま。"""
    number = (number or "").strip()
    if number.isdigit():
        return str(int(number))
    return number


def collect(
    team: str,
    kind_key: str,
    years: list[str],
    players: list[str],
    numbers: list[str] | None = None,
    sleep: float = 1.5,
) -> tuple[list[str], dict[str, dict[str, dict[str, str]]]]:
    """成績を収集する.

    引数:
        players: 抽出したい選手名 (部分一致)
        numbers: 抽出したい背番号 (正規化して一致判定)
    戻り値:
        headers: 列名リスト (背番号/選手名 を除いた成績項目)
        data: {選手名: {期間ラベル: {列名: 値}}}
              キーは実際にテーブルで見つかった選手名。
    期間ラベルは各年度と CAREER_KEY(通算)。
    """
    kind, _label = KIND_MAP[kind_key]
    numbers = [_norm_number(n) for n in (numbers or [])]
    # 期間ラベル: 各年度 + 通算
    periods = list(years) + [CAREER_KEY]

    headers: list[str] = []
    # data[実際の選手名][period] = {col: val}
    data: dict[str, dict[str, dict[str, str]]] = {}

    for i, period in enumerate(periods):
        year_param = None if period == CAREER_KEY else period
        try:
            html = fetch(team, kind, year_param)
        except Exception as e:  # noqa: BLE001
            print(f"  [WARN] {kind} {period} の取得に失敗: {e}", file=sys.stderr)
            continue

        cols, rows = parse_stats_table(html)
        # ヘッダの先頭は「背番号」なので成績項目だけ抜く
        stat_cols = cols[1:] if cols and cols[0] == "背番号" else cols
        if not headers and stat_cols:
            headers = stat_cols

        for row in rows:
            if not row:
                continue
            number, name = split_player_cell(row[0])
            values = row[1:]
            # 指定選手 (名前 or 背番号) にマッチするか
            if not _match(name, number, players, numbers):
                continue
            rec = {}
            for c, v in zip(stat_cols, values):
                rec[c] = v
            rec["_背番号"] = number
            data.setdefault(name, {})[period] = rec

        print(f"  [{kind}] {period}: 選手行 {len(rows)} 件取得")
        if i < len(periods) - 1 and sleep > 0:
            time.sleep(sleep)

    return headers, data


def _match(name: str, number: str, players: list[str], numbers: list[str]) -> bool:
    """テーブル行が、指定された選手名 or 背番号のいずれかに該当するか."""
    # 背番号マッチ
    if numbers and _norm_number(number) in numbers:
        return True
    # 名前マッチ (完全一致 or 部分一致)
    for p in players:
        if name == p or p in name or name in p:
            return True
    return False


def list_players(team: str, kind_key: str = "batter") -> list[tuple[str, str]]:
    """チームの全選手 (背番号, 名前) 一覧を通算テーブルから取得する."""
    kind, _label = KIND_MAP[kind_key]
    html = fetch(team, kind, None)
    _cols, rows = parse_stats_table(html)
    out: list[tuple[str, str]] = []
    for row in rows:
        if not row:
            continue
        number, name = split_player_cell(row[0])
        out.append((number, name))
    return out



# --------------------------------------------------------------------------- #
# 出力: CSV
# --------------------------------------------------------------------------- #
def write_csv(
    out_dir: str,
    player: str,
    kind_label: str,
    headers: list[str],
    periods_data: dict[str, dict[str, str]],
    period_order: list[str],
) -> str | None:
    """選手1名分の歴年成績を CSV 出力する. データが無ければ None."""
    present = [p for p in period_order if p in periods_data]
    if not present:
        return None
    os.makedirs(out_dir, exist_ok=True)
    fname = os.path.join(out_dir, f"{_safe(player)}_{kind_label}.csv")
    with open(fname, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["年度"] + headers)
        for period in present:
            rec = periods_data[period]
            w.writerow([period] + [rec.get(h, "") for h in headers])
    return fname


def _safe(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|\s（）()]+', "_", name).strip("_")


# --------------------------------------------------------------------------- #
# 出力: PDF
# --------------------------------------------------------------------------- #
def _find_font() -> str | None:
    for f in FONT_CANDIDATES:
        if os.path.exists(f):
            return f
    return None


def write_pdf(
    out_dir: str,
    player: str,
    sections: list[tuple[str, list[str], dict[str, dict[str, str]], list[str]]],
) -> str | None:
    """選手1名分の PDF を出力する.

    sections: [(種別ラベル, headers, periods_data, period_order), ...]
    reportlab 未インストール時は None を返す。
    """
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.units import mm
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.platypus import (
            SimpleDocTemplate,
            Table,
            TableStyle,
            Paragraph,
            Spacer,
        )
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    except ImportError:
        return None

    font_path = _find_font()
    if not font_path:
        print("  [WARN] 日本語フォントが見つかりません。PDF をスキップします。", file=sys.stderr)
        return None

    font_name = "JP"
    try:
        if font_path.lower().endswith(".ttc"):
            pdfmetrics.registerFont(TTFont(font_name, font_path, subfontIndex=0))
        else:
            pdfmetrics.registerFont(TTFont(font_name, font_path))
    except Exception as e:  # noqa: BLE001
        print(f"  [WARN] フォント登録に失敗: {e}", file=sys.stderr)
        return None

    # 出力対象があるか確認
    has_data = any(
        any(p in pdata for p in porder) for _, _, pdata, porder in sections
    )
    if not has_data:
        return None

    os.makedirs(out_dir, exist_ok=True)
    fname = os.path.join(out_dir, f"{_safe(player)}.pdf")

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "JPTitle", parent=styles["Title"], fontName=font_name, fontSize=16
    )
    h2_style = ParagraphStyle(
        "JPH2", parent=styles["Heading2"], fontName=font_name, fontSize=12
    )

    doc = SimpleDocTemplate(
        fname,
        pagesize=landscape(A4),
        leftMargin=10 * mm,
        rightMargin=10 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
    )
    elems = [Paragraph(f"{player} 成績表", title_style), Spacer(1, 6 * mm)]

    for label, headers, pdata, porder in sections:
        present = [p for p in porder if p in pdata]
        if not present:
            continue
        elems.append(Paragraph(f"{label}成績", h2_style))
        elems.append(Spacer(1, 3 * mm))

        head_row = ["年度"] + headers
        table_data = [head_row]
        for period in present:
            rec = pdata[period]
            table_data.append([period] + [rec.get(h, "") for h in headers])

        ncols = len(head_row)
        avail = landscape(A4)[0] - 20 * mm
        col_w = [max(14 * mm, avail / ncols)] * ncols
        col_w[0] = 16 * mm  # 年度列
        # 幅の再スケール
        scale = avail / sum(col_w)
        col_w = [w * scale for w in col_w]

        t = Table(table_data, colWidths=col_w, repeatRows=1)
        style = TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), font_name),
                ("FONTSIZE", (0, 0), (-1, -1), 6.5),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2c3e50")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f2f4f6")]),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]
        )
        # 通算行を強調
        for ri, period in enumerate(present, start=1):
            if period == CAREER_KEY:
                style.add("BACKGROUND", (0, ri), (-1, ri), colors.HexColor("#fdeaa8"))
                style.add("FONTSIZE", (0, ri), (-1, ri), 7)
        t.setStyle(style)
        elems.append(t)
        elems.append(Spacer(1, 8 * mm))

    doc.build(elems)
    return fname


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def parse_years(spec: str) -> list[str]:
    """"2016-2026" や "2018,2020,2022" を年度リストに展開する."""
    years: list[str] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            years.extend(str(y) for y in range(int(a), int(b) + 1))
        else:
            years.append(part)
    # 重複除去 (順序維持)
    seen = set()
    out = []
    for y in years:
        if y not in seen:
            seen.add(y)
            out.append(y)
    return out


def load_players(args: argparse.Namespace) -> list[str]:
    players: list[str] = []
    if args.players:
        players.extend([p.strip() for p in args.players.split(",") if p.strip()])
    if args.players_file:
        with open(args.players_file, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    players.append(line)
    # 重複除去
    seen = set()
    out = []
    for p in players:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="teams.one の選手成績(各年度+通算)を抽出して CSV/PDF に出力する"
    )
    ap.add_argument("--team", default="baserunnings", help="チーム識別子 (URL の一部)")
    ap.add_argument("--players", help="選手名 (カンマ区切り)")
    ap.add_argument("--players-file", help="選手名リストのファイル (1行1名)")
    ap.add_argument("--numbers", help="背番号 (カンマ区切り。例: 10,21,2)")
    ap.add_argument("--list", action="store_true",
                    help="チームの全選手 (背番号・名前) 一覧を表示して終了")
    ap.add_argument("--mode", choices=["batter", "pitcher", "both"], default="both",
                    help="抽出対象: batter/pitcher/both")
    ap.add_argument("--years", default="2016-2026", help='対象年度 (例: "2016-2026" or "2018,2020")')
    ap.add_argument("--format", default="csv,pdf", help='出力形式 (csv,pdf のカンマ区切り)')
    ap.add_argument("--output-dir", default="output", help="出力先ディレクトリ")
    ap.add_argument("--sleep", type=float, default=1.5, help="リクエスト間の待機秒数")
    args = ap.parse_args(argv)

    # --list: 全選手一覧を表示して終了
    if args.list:
        print(f"チーム: {args.team} の選手一覧 (通算テーブルより)")
        print("-" * 30)
        seen_names: set[str] = set()
        for kk in ("batter", "pitcher"):
            for number, name in list_players(args.team, kk):
                if name in seen_names:
                    continue
                seen_names.add(name)
                print(f"  背番号 {number or '-':>3}  {name}")
        return 0

    players = load_players(args)
    numbers = [n.strip() for n in args.numbers.split(",")] if args.numbers else []
    numbers = [n for n in numbers if n]
    if not players and not numbers:
        ap.error("--players / --players-file / --numbers のいずれかで選手を指定してください")

    years = parse_years(args.years)
    formats = [f.strip().lower() for f in args.format.split(",") if f.strip()]
    kind_keys = ["batter", "pitcher"] if args.mode == "both" else [args.mode]

    period_order = list(years) + [CAREER_KEY]

    cond = []
    if players:
        cond.append(f"名前: {', '.join(players)}")
    if numbers:
        cond.append(f"背番号: {', '.join(numbers)}")
    print(f"チーム: {args.team}")
    print(f"抽出条件: {' / '.join(cond)}")
    print(f"モード: {args.mode} / 年度: {years[0]}〜{years[-1]} / 形式: {','.join(formats)}")
    print("-" * 60)

    # kind_key -> (headers, data)。data のキーは実際に見つかった選手名。
    results: dict[str, tuple[list[str], dict]] = {}
    found_names: set[str] = set()
    for kk in kind_keys:
        print(f"[{KIND_MAP[kk][1]}成績] 取得中...")
        headers, data = collect(
            args.team, kk, years, players, numbers=numbers, sleep=args.sleep
        )
        results[kk] = (headers, data)
        found_names.update(data.keys())

    print("-" * 60)
    written: list[str] = []

    # 出力対象は「実際にヒットした選手名」
    for player in sorted(found_names):
        # CSV: 種別ごとに1ファイル
        if "csv" in formats:
            for kk in kind_keys:
                headers, data = results[kk]
                f = write_csv(
                    args.output_dir, player, KIND_MAP[kk][1],
                    headers, data.get(player, {}), period_order,
                )
                if f:
                    written.append(f)

        # PDF: 種別をまとめて1ファイル
        if "pdf" in formats:
            sections = []
            for kk in kind_keys:
                headers, data = results[kk]
                sections.append(
                    (KIND_MAP[kk][1], headers, data.get(player, {}), period_order)
                )
            f = write_pdf(args.output_dir, player, sections)
            if f:
                written.append(f)
            elif not _reportlab_available():
                pass  # 後でまとめて警告

    print("出力ファイル:")
    if written:
        for f in written:
            print(f"  - {f}")
    else:
        print("  (該当データが見つかりませんでした。選手名/背番号の指定を確認してください)")


    if "pdf" in formats and not _reportlab_available():
        print(
            "\n[NOTE] reportlab が未インストールのため PDF は生成されませんでした。\n"
            "        pip install reportlab を実行してください。",
            file=sys.stderr,
        )

    return 0


def _reportlab_available() -> bool:
    try:
        import reportlab  # noqa: F401
        return True
    except ImportError:
        return False


if __name__ == "__main__":
    raise SystemExit(main())
