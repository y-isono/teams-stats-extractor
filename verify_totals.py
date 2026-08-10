#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fetch_games.py の取得精度を検証するツール.

games.csv (試合単位の生カウント) を選手ごとに合算した値と、
teams.one の年度別打者成績テーブル (公式集計) を突き合わせ、
一致 / 不一致を出力する。

使い方:
    python3 verify_totals.py --input games.csv --team baserunnings --year 2026
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import defaultdict

from fetch_games import fetch_url
from teams_stats import parse_stats_table, split_player_cell

# 公式テーブルの URL (年度指定 + 未到達含む)
OFFICIAL_URL = (
    "https://teams.one/teams/{team}/stats/batters_table"
    "?search_result%5Bgame_date%5D={year}&search_result%5Bunreached%5D=1"
)

# 突き合わせる項目: (公式テーブルの列名, games.csv の列名 or None=試合数)
COMPARE_COLS = [
    ("試合数", None),
    ("打席", "打席"),
    ("打数", "打数"),
    ("安打", "安打"),
    ("本塁打", "本"),
    ("打点", "打点"),
    ("得点", "得点"),
    ("盗塁", "盗塁"),
    ("二塁打", "二塁打"),
    ("三塁打", "三塁打"),
    ("三振", "三振"),
    ("四球", "四球"),
    ("死球", "死球"),
    ("犠打", "犠打"),
    ("犠飛", "犠飛"),
    ("併殺打", "併殺打"),
]

# games.csv 側で合算する項目
GAMES_SUM_KEYS = [
    "打席", "打数", "安打", "本", "打点", "得点", "盗塁",
    "二塁打", "三塁打", "三振", "四球", "死球", "犠打", "犠飛", "併殺打",
]


def to_int(s: str) -> int:
    s = (s or "").strip()
    if not s or s == "-":
        return 0
    try:
        return int(float(s))
    except ValueError:
        return 0


def load_games_totals(path: str):
    """games.csv を読み、選手別合計と試合数を返す.

    戻り値: (totals, gamecount)
        totals[name][key] = 合計
        gamecount[name]   = 行数 (= 出場試合数)
    """
    totals: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    gamecount: dict[str, int] = defaultdict(int)
    with open(path, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            name = (row.get("選手名") or "").strip()
            if not name:
                continue
            for k in GAMES_SUM_KEYS:
                totals[name][k] += to_int(row.get(k, ""))
            gamecount[name] += 1
    return totals, gamecount


def load_official(team: str, year: int):
    """公式テーブルを取得・パースして選手別 dict を返す.

    戻り値: official[name][列名] = 値(int)
    """
    url = OFFICIAL_URL.format(team=team, year=year)
    html = fetch_url(url)
    cols, rows = parse_stats_table(html)
    stat_cols = cols[1:] if cols and cols[0] == "背番号" else cols

    official: dict[str, dict[str, int]] = {}
    for r in rows:
        if not r:
            continue
        _num, name = split_player_cell(r[0])
        vals = {}
        for c, v in zip(stat_cols, r[1:]):
            vals[c] = to_int(v)
        official[name] = vals
    return official


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="games.csv の合計と公式年度テーブルを突き合わせる"
    )
    ap.add_argument("--input", default="output/games.csv", help="fetch_games.py の出力 CSV")
    ap.add_argument("--team", default="baserunnings", help="チーム識別子")

    ap.add_argument("--year", type=int, default=2026, help="照合する年度")
    args = ap.parse_args(argv)

    print(f"公式テーブルを取得中: team={args.team} year={args.year}")
    official = load_official(args.team, args.year)
    print(f"  公式: {len(official)} 選手")

    totals, gamecount = load_games_totals(args.input)
    print(f"  自前(games.csv): {len(totals)} 選手")
    print("=" * 60)

    # 公式に載っている選手を基準に比較 (打者テーブルの掲載選手)
    all_ok = True
    mismatch_lines: list[str] = []

    for name in official:
        of = official[name]
        for ocol, gcol in COMPARE_COLS:
            o_val = of.get(ocol, 0)
            if gcol is None:
                g_val = gamecount.get(name, 0)
            else:
                g_val = totals.get(name, {}).get(gcol, 0)
            if o_val != g_val:
                all_ok = False
                mismatch_lines.append(
                    f"  {name:<10} {ocol:<6} 公式={o_val:>4}  自前={g_val:>4}  (差 {g_val - o_val:+d})"
                )

    # games.csv にしかいない選手 (公式打者テーブル未掲載) を検出
    only_in_games = [n for n in totals if n not in official]

    if mismatch_lines:
        print("【不一致の項目】")
        for line in mismatch_lines:
            print(line)
    else:
        print("【全選手・全項目 一致】")

    if only_in_games:
        print("-" * 60)
        print("【games.csv のみに存在 (公式打者テーブル未掲載)】")
        for n in sorted(only_in_games):
            print(f"  {n} (出場 {gamecount[n]} 試合 / 打席 {totals[n].get('打席', 0)})")

    print("=" * 60)
    if all_ok:
        print("結果: 公式掲載選手について全項目が一致しました ✅")
    else:
        print(f"結果: 差分あり ({len(mismatch_lines)} 項目)。上記を確認してください ⚠️")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
