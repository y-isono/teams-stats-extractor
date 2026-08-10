#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""teams.one 試合別打者成績の一括取得ツール.

teams.one (草野球チーム成績管理サービス) の試合一覧を全ページ巡回し、
各試合の打者成績 (自チーム) を「1行 = 1選手 × 1試合」の生カウントで CSV に保存する。

使い方の例:
    # 2025〜2026 シーズンの全試合・全選手成績を games.csv に保存
    python3 fetch_games.py --team baserunnings --years 2025,2026 --output games.csv

    # 年の範囲指定も可能
    python3 fetch_games.py --years 2024-2026

この CSV を plot_monthly_ops.py に渡すと、月別の出塁率 / OPS グラフを描画できる。

依存:
    - 取得/パース: 標準ライブラリのみ (urllib, html.parser)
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

GAME_LIST_URL = "https://teams.one/teams/{team}/game"
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) teams-stats-extractor"

# 出力 CSV の列順 (先頭のメタ情報 + 成績項目)
META_COLS = ["game_id", "日付", "年", "月", "背番号", "選手名"]

# stats_batting テーブルから拾う成績項目 (順不同で dict 参照するので順序は表示用)
STAT_COLS = [
    "出場", "打順", "守備",
    "打席", "打数", "安打", "本", "打点", "得点", "盗塁",
    "二塁打", "三塁打", "得点圏打数", "得点圏安打",
    "三振", "四球", "死球", "犠打", "犠飛", "併殺打",
    "敵失", "失策", "盗塁死", "盗塁阻止",
]


# --------------------------------------------------------------------------- #
# HTTP 取得
# --------------------------------------------------------------------------- #
def fetch_url(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read()
    return raw.decode("utf-8", errors="replace")


# --------------------------------------------------------------------------- #
# 試合一覧のパース (game_id -> 日付)
# --------------------------------------------------------------------------- #
# <a class="toDetailLink" href="/teams/<team>/game/950626"> ... <p class="date">2026/3/8...
GAME_BLOCK_RE = re.compile(
    r'href="/teams/[^/]+/game/(\d+)".*?<p class="date">\s*'
    r'(\d{4})/(\d{1,2})/(\d{1,2})',
    re.DOTALL,
)


def parse_game_list(html: str) -> list[tuple[str, str, int, int]]:
    """試合一覧 HTML から [(game_id, 'YYYY/M/D', year, month), ...] を返す."""
    out: list[tuple[str, str, int, int]] = []
    for m in GAME_BLOCK_RE.finditer(html):
        gid, y, mo, d = m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4))
        date_str = f"{y}/{mo}/{d}"
        out.append((gid, date_str, y, mo))
    return out


def collect_game_ids(
    team: str, years: set[int], sleep: float, max_pages: int = 200
) -> list[tuple[str, str, int, int]]:
    """全ページを巡回して対象年の (game_id, 日付, 年, 月) を集める."""
    base = GAME_LIST_URL.format(team=team)
    all_games: list[tuple[str, str, int, int]] = []
    seen_ids: set[str] = set()
    page = 1
    while page <= max_pages:
        url = base if page == 1 else f"{base}?page={page}"
        try:
            html = fetch_url(url)
        except Exception as e:  # noqa: BLE001
            print(f"  [WARN] 一覧 page={page} の取得に失敗: {e}", file=sys.stderr)
            break

        games = parse_game_list(html)
        # このページに新規 game_id が無ければ終端とみなす
        new_games = [g for g in games if g[0] not in seen_ids]
        if not new_games:
            break
        for g in new_games:
            seen_ids.add(g[0])
            all_games.append(g)

        n_target = sum(1 for g in new_games if g[2] in years)
        print(f"  [一覧] page={page}: {len(new_games)} 試合 (対象年 {n_target} 件)")
        page += 1
        if sleep > 0:
            time.sleep(sleep)

    # 対象年でフィルタ
    filtered = [g for g in all_games if g[2] in years]
    # 日付順 (古い順) にソート
    filtered.sort(key=lambda g: (g[2], g[3], g[0]))
    return filtered


# --------------------------------------------------------------------------- #
# 個別ゲームページの打者成績パース
# --------------------------------------------------------------------------- #
class BattingStatsParser(HTMLParser):
    """個別ゲームページの <table class="stats_batting ..."> をパースする.

    ヘッダ: <thead class="score-list-title"><tr><th>#</th><th>選手名</th>...</tr></thead>
    行:     <tbody><tr><td>背番号</td><td><a ...>名前</a></td><td>出場</td>...
    """

    def __init__(self) -> None:
        super().__init__()
        self._in_target_table = False
        self._table_done = False
        self._depth = 0  # 対象テーブル内での table ネスト深さ
        self._in_thead = False
        self._in_tfoot = False
        self._in_row = False

        self._in_cell = False
        self._cell_parts: list[str] = []
        self._cur_row: list[str] = []

        self.headers: list[str] = []
        self.rows: list[list[str]] = []

    def handle_starttag(self, tag, attrs):  # noqa: D102
        if self._table_done:
            return
        attrd = dict(attrs)
        cls = attrd.get("class", "") or ""
        if tag == "table":
            if not self._in_target_table and "stats_batting" in cls:
                self._in_target_table = True
                self._depth = 1
            elif self._in_target_table:
                self._depth += 1
            return
        if not self._in_target_table:
            return
        if tag == "thead":
            self._in_thead = True
        elif tag == "tfoot":
            self._in_tfoot = True
        elif tag == "tr":
            self._in_row = True
            self._cur_row = []
        elif tag in ("td", "th"):
            self._in_cell = True
            self._cell_parts = []


    def handle_endtag(self, tag):  # noqa: D102
        if self._table_done or not self._in_target_table:
            return
        if tag == "table":
            self._depth -= 1
            if self._depth <= 0:
                self._in_target_table = False
                self._table_done = True
            return
        if tag == "thead":
            self._in_thead = False
        elif tag == "tfoot":
            self._in_tfoot = False
        elif tag in ("td", "th"):
            text = "".join(self._cell_parts)
            text = re.sub(r"\s+", " ", text).strip()
            if self._in_thead:
                if text:
                    self.headers.append(text)
            else:
                self._cur_row.append(text)
            self._in_cell = False
        elif tag == "tr":
            # thead / tfoot の見出し行は除外し、tbody のデータ行のみ採用
            if (
                self._in_row
                and not self._in_thead
                and not self._in_tfoot
                and self._cur_row
            ):
                self.rows.append(self._cur_row)
            self._in_row = False


    def handle_data(self, data):  # noqa: D102
        if self._in_cell:
            self._cell_parts.append(data)


def parse_batting(html: str) -> tuple[list[str], list[list[str]]]:
    p = BattingStatsParser()
    p.feed(html)
    return p.headers, p.rows


def game_url(team: str, game_id: str) -> str:
    return f"https://teams.one/teams/{team}/game/{game_id}"


# --------------------------------------------------------------------------- #
# メイン
# --------------------------------------------------------------------------- #
def parse_years(spec: str) -> set[int]:
    years: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            years.update(range(int(a), int(b) + 1))
        else:
            years.add(int(part))
    return years


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="teams.one の全試合・全選手の打者成績を CSV に保存する"
    )
    ap.add_argument("--team", default="baserunnings", help="チーム識別子 (URL の一部)")
    ap.add_argument("--years", default="2026",
                    help='対象年度 (例: "2025,2026" or "2024-2026")')
    ap.add_argument("--output", default="output/games.csv", help="出力 CSV ファイル")

    ap.add_argument("--sleep", type=float, default=1.5, help="リクエスト間の待機秒数")
    args = ap.parse_args(argv)

    years = parse_years(args.years)
    print(f"チーム: {args.team} / 対象年: {sorted(years)}")
    print("-" * 60)

    print("[1/2] 試合一覧を巡回中...")
    games = collect_game_ids(args.team, years, sleep=args.sleep)
    print(f"  → 対象試合数: {len(games)}")
    print("-" * 60)

    print("[2/2] 各試合の打者成績を取得中...")
    all_rows: list[dict[str, str]] = []
    for i, (gid, date_str, year, month) in enumerate(games, 1):
        try:
            html = fetch_url(game_url(args.team, gid))
        except Exception as e:  # noqa: BLE001
            print(f"  [WARN] game {gid} ({date_str}) 取得失敗: {e}", file=sys.stderr)
            continue

        headers, rows = parse_batting(html)
        # ヘッダ例: ['#', '選手名', '出場', '打順', '守備', '打席', ...]
        n_players = 0
        for row in rows:
            if len(row) < 2:
                continue
            rec: dict[str, str] = {}
            # ヘッダと値を対応付け
            for col, val in zip(headers, row):
                rec[col] = val
            number = rec.get("#", row[0] if row else "")
            name = rec.get("選手名", row[1] if len(row) > 1 else "")
            if not name:
                continue
            out_rec: dict[str, str] = {
                "game_id": gid,
                "日付": date_str,
                "年": str(year),
                "月": str(month),
                "背番号": number,
                "選手名": name,
            }
            for c in STAT_COLS:
                out_rec[c] = rec.get(c, "")
            all_rows.append(out_rec)
            n_players += 1

        print(f"  ({i}/{len(games)}) game {gid} {date_str}: {n_players} 選手")
        if i < len(games) and args.sleep > 0:
            time.sleep(args.sleep)

    # CSV 出力 (出力先ディレクトリが無ければ作成)
    fieldnames = META_COLS + STAT_COLS
    out_dir = os.path.dirname(args.output)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    with open(args.output, "w", encoding="utf-8-sig", newline="") as f:

        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for r in all_rows:
            w.writerow(r)

    print("-" * 60)
    print(f"出力: {args.output} ({len(all_rows)} 行)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
