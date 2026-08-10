#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""試合別成績 CSV から、月別の出塁率 (OBP) / OPS グラフを描画するツール.

fetch_games.py が出力した「1行 = 1選手 × 1試合」の生カウント CSV を読み込み、
選手 × 年月ごとに生カウントを合算してから、月別の出塁率・長打率・OPS を算出する。
合計打席 (--min-pa) または合計試合数 (--min-games) が閾値以上の選手を抽出し、
1枚の画像に「上段: 月別 出塁率」「下段: 月別 OPS」の 2 グラフを重ねて描画する。

使い方の例:
    # games.csv を読み、合計30打席以上の選手の月別グラフを出力
    python3 plot_monthly_ops.py --input games.csv --min-pa 30

    # 試合数で絞る場合
    python3 plot_monthly_ops.py --input games.csv --min-games 5

指標の定義:
    出塁率 OBP = (安打 + 四球 + 死球) / (打数 + 四球 + 死球 + 犠飛)
    塁打        = 単打 + 2*二塁打 + 3*三塁打 + 4*本塁打
                = (安打 - 二塁打 - 三塁打 - 本) + 2*二塁打 + 3*三塁打 + 4*本
    長打率 SLG  = 塁打 / 打数
    OPS         = OBP + SLG

依存:
    - matplotlib (グラフ描画)
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
from collections import defaultdict


# --------------------------------------------------------------------------- #
# 集計
# --------------------------------------------------------------------------- #
# 合算対象の生カウント項目
SUM_KEYS = ["打席", "打数", "安打", "本", "二塁打", "三塁打", "四球", "死球", "犠飛"]


def _to_int(s: str) -> int:
    s = (s or "").strip()
    if not s or s == "-":
        return 0
    try:
        return int(float(s))
    except ValueError:
        return 0


def load_and_aggregate(
    path: str,
) -> tuple[dict[str, dict[str, dict[str, int]]], dict[str, int], dict[str, int]]:
    """CSV を読み、集計結果を返す.

    戻り値:
        data[選手][年月][項目] = 合計 ("試合数" も含む)
        total_pa[選手] = 合計打席
        team_games[年月] = チームの試合数 (その月のユニークな game_id 数)
    年月キーは 'YYYY-MM' 形式。
    """
    # data[name][ym][key] = int
    data: dict[str, dict[str, dict[str, int]]] = defaultdict(
        lambda: defaultdict(lambda: defaultdict(int))
    )
    total_pa: dict[str, int] = defaultdict(int)
    # 月別のユニーク game_id を集める
    month_game_ids: dict[str, set[str]] = defaultdict(set)

    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            name = (row.get("選手名") or "").strip()
            if not name:
                continue
            year = _to_int(row.get("年", ""))
            month = _to_int(row.get("月", ""))
            if year == 0 or month == 0:
                continue
            ym = f"{year:04d}-{month:02d}"
            bucket = data[name][ym]
            for k in SUM_KEYS:
                bucket[k] += _to_int(row.get(k, ""))
            bucket["試合数"] += 1
            total_pa[name] += _to_int(row.get("打席", ""))

            gid = (row.get("game_id") or "").strip()
            if gid:
                month_game_ids[ym].add(gid)

    team_games = {ym: len(ids) for ym, ids in month_game_ids.items()}
    return data, total_pa, team_games



def compute_rates(counts: dict[str, int]) -> tuple[float | None, float | None, float | None]:
    """生カウントから (OBP, SLG, OPS) を計算する. 分母 0 は None."""
    ab = counts.get("打数", 0)
    h = counts.get("安打", 0)
    bb = counts.get("四球", 0)
    hbp = counts.get("死球", 0)
    sf = counts.get("犠飛", 0)
    doubles = counts.get("二塁打", 0)
    triples = counts.get("三塁打", 0)
    hr = counts.get("本", 0)

    obp_den = ab + bb + hbp + sf
    obp = (h + bb + hbp) / obp_den if obp_den > 0 else None

    singles = h - doubles - triples - hr
    tb = singles + 2 * doubles + 3 * triples + 4 * hr
    slg = tb / ab if ab > 0 else None

    ops = (obp + slg) if (obp is not None and slg is not None) else None
    return obp, slg, ops


def compute_team_monthly(
    data: dict[str, dict[str, dict[str, int]]],
    all_months: list[str],
) -> dict[str, dict[str, int]]:
    """全選手を対象に、年月ごとの生カウント合計を返す (チーム平均の母数).

    戻り値: team[ym][項目] = 合計 (その月に出場した全選手の合算)
    """
    team: dict[str, dict[str, int]] = {ym: defaultdict(int) for ym in all_months}
    for name in data:
        for ym, counts in data[name].items():
            if ym not in team:
                continue
            for k in SUM_KEYS:
                team[ym][k] += counts.get(k, 0)
            team[ym]["試合数"] += counts.get("試合数", 0)
    return team


# --------------------------------------------------------------------------- #
# フォント
# --------------------------------------------------------------------------- #

FONT_CANDIDATES = [
    "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
]


def setup_japanese_font():
    """matplotlib に日本語フォントを設定する. 見つかったフォント名を返す."""
    import matplotlib
    from matplotlib import font_manager

    for path in FONT_CANDIDATES:
        if os.path.exists(path):
            try:
                font_manager.fontManager.addfont(path)
                name = font_manager.FontProperties(fname=path).get_name()
                matplotlib.rcParams["font.family"] = name
                matplotlib.rcParams["axes.unicode_minus"] = False
                return name
            except Exception:  # noqa: BLE001
                continue
    print("  [WARN] 日本語フォントが見つかりません。文字化けする可能性があります。",
          file=sys.stderr)
    return None


# --------------------------------------------------------------------------- #
# X 軸ラベル (年月 + 試合数)
# --------------------------------------------------------------------------- #
def _month_labels(
    all_months: list[str], team_games: dict[str, int], sep: str = "\n"
) -> list[str]:
    """'2026-06' + 改行 + '(3試合)' 形式のラベル一覧を返す."""
    out = []
    for ym in all_months:
        n = team_games.get(ym, 0)
        out.append(f"{ym}{sep}({n}試合)")
    return out


# --------------------------------------------------------------------------- #
# 描画
# --------------------------------------------------------------------------- #
def plot(
    data: dict[str, dict[str, dict[str, int]]],
    players: list[str],
    all_months: list[str],
    output: str,
    min_desc: str,
    team_games: dict[str, int],
) -> None:

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    setup_japanese_font()

    x = list(range(len(all_months)))

    fig, (ax_obp, ax_ops) = plt.subplots(
        2, 1, figsize=(max(10, len(all_months) * 0.9), 11), sharex=True
    )

    # カラーマップ (選手が多くても区別しやすいよう tab20)
    cmap = plt.get_cmap("tab20")

    for idx, name in enumerate(players):
        color = cmap(idx % 20)
        obp_y: list[float | None] = []
        ops_y: list[float | None] = []
        for ym in all_months:
            counts = data[name].get(ym)
            if counts:
                obp, _slg, ops = compute_rates(counts)
            else:
                obp = ops = None
            obp_y.append(obp)
            ops_y.append(ops)

        # None を除いてプロット (欠測月は線を繋がず飛ばす)
        _plot_series(ax_obp, x, obp_y, name, color)
        _plot_series(ax_ops, x, ops_y, name, color)

    for ax, title, ylabel in (
        (ax_obp, "月別 出塁率 (OBP)", "出塁率"),
        (ax_ops, "月別 OPS", "OPS"),
    ):
        ax.set_title(title, fontsize=13)
        ax.set_ylabel(ylabel)
        ax.grid(True, linestyle=":", alpha=0.6)
        ax.set_xticks(x)
        ax.set_xticklabels(
            _month_labels(all_months, team_games, sep="\n"),
            rotation=45, ha="right", fontsize=8,
        )

    ax_ops.set_xlabel("年月 (下段は月別チーム試合数)")


    # 凡例は figure 右外にまとめて 1 つ
    handles, labels = ax_obp.get_legend_handles_labels()
    fig.legend(
        handles, labels, loc="center left", bbox_to_anchor=(1.0, 0.5),
        fontsize=9, title="選手",
    )

    fig.suptitle(f"月別 出塁率 / OPS 推移 ({min_desc})", fontsize=15)
    fig.tight_layout(rect=[0, 0, 0.88, 0.97])

    os.makedirs(os.path.dirname(output) or ".", exist_ok=True)
    fig.savefig(output, dpi=150, bbox_inches="tight")
    plt.close(fig)


def _plot_series(ax, x, y, label, color):
    """None を含む系列を、欠測は分断してプロットする."""
    xs: list[int] = []
    ys: list[float] = []
    plotted_label = False
    seg_x: list[int] = []
    seg_y: list[float] = []

    def flush():
        nonlocal plotted_label, seg_x, seg_y
        if not seg_x:
            return
        lbl = label if not plotted_label else None
        ax.plot(seg_x, seg_y, marker="o", markersize=4, linewidth=1.5,
                color=color, label=lbl)
        plotted_label = True
        seg_x, seg_y = [], []

    for xi, yi in zip(x, y):
        if yi is None:
            flush()
        else:
            seg_x.append(xi)
            seg_y.append(yi)
    flush()

    # 全て単独点 (線にならない) 場合でも凡例に出るよう散布
    _ = (xs, ys)


# --------------------------------------------------------------------------- #
# 月別集計 CSV
# --------------------------------------------------------------------------- #
def write_monthly_csv(
    data: dict[str, dict[str, dict[str, int]]],
    players: list[str],
    all_months: list[str],
    output: str,
) -> None:
    os.makedirs(os.path.dirname(output) or ".", exist_ok=True)
    with open(output, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["選手名", "年月", "試合数", "打席", "打数", "安打",
                    "出塁率", "長打率", "OPS"])
        for name in players:
            for ym in all_months:
                counts = data[name].get(ym)
                if not counts:
                    continue
                obp, slg, ops = compute_rates(counts)
                w.writerow([
                    name, ym,
                    counts.get("試合数", 0),
                    counts.get("打席", 0),
                    counts.get("打数", 0),
                    counts.get("安打", 0),
                    f"{obp:.3f}" if obp is not None else "",
                    f"{slg:.3f}" if slg is not None else "",
                    f"{ops:.3f}" if ops is not None else "",
                ])


# --------------------------------------------------------------------------- #
# 描画: Plotly (インタラクティブ HTML)
# --------------------------------------------------------------------------- #
def _fmt_rate(v: float | None) -> str:
    return f"{v:.3f}" if v is not None else "-"


def plot_html(
    data: dict[str, dict[str, dict[str, int]]],
    players: list[str],
    all_months: list[str],
    output: str,
    min_desc: str,
    team_games: dict[str, int],
) -> None:
    """Plotly で、ホバー表示付き + スマホ対応の独自凡例つき HTML を出力する.

    上段 = 出塁率、下段 = OPS の 2 段。各点ホバーで
    打席 / 安打 / 塁打 / 四球 / 本塁打 / 出塁率 / 長打率 / OPS を表示。
    Plotly 標準凡例は消し、グラフ右に「表示ON/OFF」「単独表示ON/OFF」ボタン付きの
    独自凡例パネルを置く (スマホでもタップで操作できる)。
    """
    import json
    import plotly.graph_objects as go
    import plotly.io as pio
    from plotly.subplots import make_subplots

    # 選手ごとに色を固定 (定性カラー)
    import plotly.express as px
    palette = px.colors.qualitative.Alphabet + px.colors.qualitative.Dark24

    fig = make_subplots(
        rows=2, cols=1, shared_xaxes=True,
        vertical_spacing=0.08,
        subplot_titles=("月別 出塁率 (OBP)", "月別 OPS"),
    )

    hover = (
        "<b>%{fullData.name}</b><br>"
        "年月: %{x}<br>"
        "打席: %{customdata[0]}　安打: %{customdata[1]}<br>"
        "塁打: %{customdata[2]}　四球: %{customdata[3]}　本塁打: %{customdata[4]}<br>"
        "出塁率: %{customdata[5]}　長打率: %{customdata[6]}<br>"
        "<b>OPS: %{customdata[7]}</b>"
        "<extra></extra>"
    )

    # 凡例メタ: [{name, color, obp, ops(トレースindex)}] の順で保持
    legend_meta: list[dict] = []

    def _series(name: str, counts_of):
        """指定 name の (xs, obp_ys, ops_ys, custom) を作る."""
        xs: list[str] = []
        obp_ys: list[float | None] = []
        ops_ys: list[float | None] = []
        custom: list[list] = []
        for ym in all_months:
            counts = counts_of(ym)
            if not counts or counts.get("打席", 0) == 0 and not counts.get("打数", 0):
                # 完全欠測 or データ無し
                if not counts:
                    xs.append(ym)
                    obp_ys.append(None)
                    ops_ys.append(None)
                    custom.append(["-", "-", "-", "-", "-", "-", "-", "-"])
                    continue
            obp, slg, ops = compute_rates(counts)
            pa = counts.get("打席", 0)
            h = counts.get("安打", 0)
            bb = counts.get("四球", 0)
            hr = counts.get("本", 0)
            doubles = counts.get("二塁打", 0)
            triples = counts.get("三塁打", 0)
            singles = h - doubles - triples - hr
            tb = singles + 2 * doubles + 3 * triples + 4 * hr
            xs.append(ym)
            obp_ys.append(obp)
            ops_ys.append(ops)
            custom.append([
                pa, h, tb, bb, hr,
                _fmt_rate(obp), _fmt_rate(slg), _fmt_rate(ops),
            ])
        return xs, obp_ys, ops_ys, custom

    # --- 選手 ---
    for idx, name in enumerate(players):
        color = palette[idx % len(palette)]
        xs, obp_ys, ops_ys, custom = _series(name, lambda ym, n=name: data[n].get(ym))
        obp_idx = len(fig.data)
        fig.add_trace(
            go.Scatter(
                x=xs, y=obp_ys, customdata=custom, name=name,
                mode="lines+markers", connectgaps=False,
                showlegend=False, line=dict(color=color),
                marker=dict(size=7), hovertemplate=hover,
            ),
            row=1, col=1,
        )
        ops_idx = len(fig.data)
        fig.add_trace(
            go.Scatter(
                x=xs, y=ops_ys, customdata=custom, name=name,
                mode="lines+markers", connectgaps=False,
                showlegend=False, line=dict(color=color),
                marker=dict(size=7), hovertemplate=hover,
            ),
            row=2, col=1,
        )
        legend_meta.append(
            {"name": name, "color": color, "obp": obp_idx, "ops": ops_idx,
             "team": False}
        )

    # --- チーム平均 ---
    team_monthly = compute_team_monthly(data, all_months)
    team_name = "チーム平均"
    txs, tobp, tops, tcustom = _series(team_name, lambda ym: team_monthly.get(ym))
    team_line = dict(color="black", width=3.5, dash="dash")
    team_hover = hover.replace("%{fullData.name}", "チーム平均")
    t_obp_idx = len(fig.data)
    fig.add_trace(
        go.Scatter(
            x=txs, y=tobp, customdata=tcustom, name=team_name,
            mode="lines+markers", connectgaps=False, showlegend=False,
            line=team_line, marker=dict(size=8, symbol="diamond"),
            hovertemplate=team_hover,
        ),
        row=1, col=1,
    )
    t_ops_idx = len(fig.data)
    fig.add_trace(
        go.Scatter(
            x=txs, y=tops, customdata=tcustom, name=team_name,
            mode="lines+markers", connectgaps=False, showlegend=False,
            line=team_line, marker=dict(size=8, symbol="diamond"),
            hovertemplate=team_hover,
        ),
        row=2, col=1,
    )
    legend_meta.append(
        {"name": team_name, "color": "#000000", "obp": t_obp_idx,
         "ops": t_ops_idx, "team": True}
    )

    fig.update_layout(
        title=f"月別 出塁率 / OPS 推移 ({min_desc})",
        hovermode="closest",
        template="plotly_white",
        height=850,
        showlegend=False,
        margin=dict(r=20),
        font=dict(family="Hiragino Sans, Arial Unicode MS, sans-serif"),
    )
    fig.update_yaxes(title_text="出塁率", row=1, col=1)
    fig.update_yaxes(title_text="OPS", row=2, col=1)
    ticktext = _month_labels(all_months, team_games, sep="<br>")
    fig.update_xaxes(
        type="category", categoryorder="array", categoryarray=all_months,
        tickmode="array", tickvals=all_months, ticktext=ticktext,
    )
    fig.update_xaxes(title_text="年月 (カッコ内は月別チーム試合数)", row=2, col=1)

    # --- グラフ本体を div として取得 (Plotly.js は CDN) ---
    div_id = "opsgraph"
    graph_html = pio.to_html(
        fig, include_plotlyjs="cdn", full_html=False, div_id=div_id,
        config={"responsive": True},
    )

    # --- 独自凡例パネル + 制御 JS を組み立て ---
    meta_json = json.dumps(legend_meta, ensure_ascii=False)
    team_ops_idx = t_ops_idx  # 参照用
    total_traces = len(fig.data)

    page = _build_gas_page(
        graph_html=graph_html,
        div_id=div_id,
        meta_json=meta_json,
        total_traces=total_traces,
        title=f"月別 出塁率 / OPS 推移 ({min_desc})",
    )

    os.makedirs(os.path.dirname(output) or ".", exist_ok=True)
    with open(output, "w", encoding="utf-8") as f:
        f.write(page)


def _build_gas_page(
    graph_html: str,
    div_id: str,
    meta_json: str,
    total_traces: int,
    title: str,
) -> str:
    """グラフ div + 独自凡例パネル + 制御 JS をまとめた完全 HTML を返す."""
    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<base target="_top" />
<title>{title}</title>
<style>
  body {{ font-family: "Hiragino Sans", "Arial Unicode MS", sans-serif; margin: 0; padding: 8px; }}
  .wrap {{ display: flex; flex-wrap: wrap; gap: 12px; align-items: flex-start; }}
  .graph {{ flex: 1 1 640px; min-width: 320px; }}
  .legend {{ flex: 0 0 300px; max-width: 100%; border: 1px solid #ddd; border-radius: 8px; padding: 8px; }}
  .legend h3 {{ margin: 4px 0 8px; font-size: 14px; }}
  .legend-row {{ display: flex; align-items: center; gap: 6px; padding: 4px 2px; border-bottom: 1px solid #f0f0f0; }}
  .swatch {{ width: 14px; height: 14px; border-radius: 3px; flex: 0 0 auto; }}
  .pname {{ flex: 1 1 auto; font-size: 13px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
  .btn {{ font-size: 12px; padding: 4px 8px; border: 1px solid #bbb; border-radius: 6px; background: #fff; cursor: pointer; flex: 0 0 auto; }}
  .btn.on {{ background: #2c7; border-color: #2c7; color: #fff; }}
  .btn.solo-on {{ background: #e67; border-color: #e67; color: #fff; }}
  .reset {{ width: 100%; margin-top: 8px; padding: 8px; font-size: 13px; font-weight: bold;
            border: 1px solid #2c3e50; border-radius: 6px; background: #2c3e50; color: #fff; cursor: pointer; }}
  .hint {{ font-size: 11px; color: #666; margin: 4px 0 8px; }}
</style>
</head>
<body>
<div class="wrap">
  <div class="graph">
    {graph_html}
  </div>
  <div class="legend">
    <h3>選手 (タップで切替)</h3>
    <div class="hint">「表示」= その選手を出す/隠す ／ 「単独」= その選手＋チーム平均だけ表示</div>
    <div id="legendRows"></div>
    <button class="reset" id="resetBtn">全員表示 (リセット)</button>
  </div>
</div>
<script>
  var GRAPH_ID = {div_id!r};
  var META = {meta_json};
  var TOTAL = {total_traces};
  var soloName = null;              // 現在単独表示中の選手名 (null = 単独なし)
  var visibleSet = {{}};            // name -> bool (表示ON/OFF状態)
  META.forEach(function(m) {{ visibleSet[m.name] = true; }});

  function gd() {{ return document.getElementById(GRAPH_ID); }}

  // META から name -> [obpIdx, opsIdx] を引く
  function idxOf(name) {{
    for (var i = 0; i < META.length; i++) {{
      if (META[i].name === name) return [META[i].obp, META[i].ops];
    }}
    return [];
  }}

  // 現在の状態(soloName / visibleSet)から各トレースの visible 配列を作って一括適用
  function apply() {{
    var vis = new Array(TOTAL).fill(true);
    META.forEach(function(m) {{
      var show;
      if (soloName) {{
        // 単独表示中: soloName 本人 + チーム平均のみ表示
        show = (m.name === soloName) || m.team;
      }} else {{
        show = visibleSet[m.name];
      }}
      vis[m.obp] = show;
      vis[m.ops] = show;
    }});
    Plotly.restyle(gd(), {{"visible": vis.map(function(v) {{ return v ? true : "legendonly"; }})}});
    renderButtons();
  }}

  function renderButtons() {{
    META.forEach(function(m) {{
      var showBtn = document.getElementById("show_" + m.idx);
      var soloBtn = document.getElementById("solo_" + m.idx);
      if (!showBtn || !soloBtn) return;
      // 表示ボタン
      var isShown = soloName ? ((m.name === soloName) || m.team) : visibleSet[m.name];
      showBtn.classList.toggle("on", !!isShown);
      showBtn.textContent = isShown ? "表示ON" : "表示OFF";
      // 単独ボタン
      var isSolo = (soloName === m.name);
      soloBtn.classList.toggle("solo-on", isSolo);
      soloBtn.textContent = isSolo ? "単独ON" : "単独OFF";
      // 単独表示中は他の「表示」ボタンは無効化 (誤操作防止)
      showBtn.disabled = !!soloName && !isSolo && !m.team;
      showBtn.style.opacity = showBtn.disabled ? 0.4 : 1;
    }});
  }}

  function toggleShow(name) {{
    if (soloName) return;            // 単独表示中は個別表示切替を無効
    visibleSet[name] = !visibleSet[name];
    apply();
  }}

  function toggleSolo(name) {{
    soloName = (soloName === name) ? null : name;
    apply();
  }}

  function resetAll() {{
    soloName = null;
    META.forEach(function(m) {{ visibleSet[m.name] = true; }});
    apply();
  }}

  // 凡例行を生成
  (function buildLegend() {{
    var box = document.getElementById("legendRows");
    META.forEach(function(m, i) {{
      m.idx = i;
      var row = document.createElement("div");
      row.className = "legend-row";

      var sw = document.createElement("span");
      sw.className = "swatch";
      sw.style.background = m.color;
      row.appendChild(sw);

      var nm = document.createElement("span");
      nm.className = "pname";
      nm.textContent = m.name;
      row.appendChild(nm);

      var showBtn = document.createElement("button");
      showBtn.className = "btn on";
      showBtn.id = "show_" + i;
      showBtn.textContent = "表示ON";
      showBtn.onclick = function() {{ toggleShow(m.name); }};
      row.appendChild(showBtn);

      var soloBtn = document.createElement("button");
      soloBtn.className = "btn";
      soloBtn.id = "solo_" + i;
      soloBtn.textContent = "単独OFF";
      soloBtn.onclick = function() {{ toggleSolo(m.name); }};
      row.appendChild(soloBtn);

      box.appendChild(row);
    }});
    document.getElementById("resetBtn").onclick = resetAll;
    renderButtons();
  }})();
</script>
</body>
</html>
"""



# --------------------------------------------------------------------------- #
# メイン
# --------------------------------------------------------------------------- #
def main(argv: list[str] | None = None) -> int:

    ap = argparse.ArgumentParser(
        description="試合別成績 CSV から月別 出塁率/OPS グラフを描画する"
    )
    ap.add_argument("--input", default="output/games.csv", help="fetch_games.py が出力した CSV")

    ap.add_argument("--min-pa", type=int, default=None,
                    help="合計打席の下限 (これ以上の選手を抽出)")
    ap.add_argument("--min-games", type=int, default=None,
                    help="合計試合数の下限 (これ以上の選手を抽出)")
    ap.add_argument("--output-dir", default="output", help="出力先ディレクトリ")
    ap.add_argument("--output", default=None,
                    help="PNG グラフのパス (既定: <output-dir>/monthly_ops.png)")
    ap.add_argument("--format", default="png,html",
                    help="出力形式 (png / html のカンマ区切り。html はホバー対応)")
    ap.add_argument("--label", default=None,
                    help="出力ファイル名に付けるラベル (例: 2026 → monthly_ops_2026.html)")
    args = ap.parse_args(argv)


    formats = [f.strip().lower() for f in args.format.split(",") if f.strip()]


    if args.min_pa is None and args.min_games is None:
        args.min_pa = 30  # 既定は合計30打席

    if not os.path.exists(args.input):
        ap.error(f"入力 CSV が見つかりません: {args.input}")

    data, total_pa, team_games = load_and_aggregate(args.input)
    if not data:
        print("データがありません。CSV の中身を確認してください。", file=sys.stderr)
        return 1


    # 抽出条件
    def total_games(name: str) -> int:
        return sum(c.get("試合数", 0) for c in data[name].values())

    players: list[str] = []
    for name in data:
        ok = True
        if args.min_pa is not None and total_pa[name] < args.min_pa:
            ok = False
        if args.min_games is not None and total_games(name) < args.min_games:
            ok = False
        if ok:
            players.append(name)

    # 合計打席の多い順に並べる (凡例と色の割当を安定させる)
    players.sort(key=lambda n: (-total_pa[n], n))

    if not players:
        print("抽出条件に合う選手がいません。--min-pa / --min-games を緩めてください。",
              file=sys.stderr)
        return 1

    # 全対象月 (昇順)
    months_set: set[str] = set()
    for name in players:
        months_set.update(data[name].keys())
    all_months = sorted(months_set)

    # 抽出条件の説明文
    conds = []
    if args.min_pa is not None:
        conds.append(f"合計{args.min_pa}打席以上")
    if args.min_games is not None:
        conds.append(f"合計{args.min_games}試合以上")
    min_desc = " かつ ".join(conds)

    print(f"抽出選手: {len(players)} 名 ({min_desc})")
    for name in players:
        print(f"  - {name} (合計 {total_pa[name]} 打席 / {total_games(name)} 試合)")
    print(f"対象月: {all_months[0]} 〜 {all_months[-1]} ({len(all_months)} ヶ月)")

    # 出力パス (--label 指定時はファイル名に付与: monthly_ops_2026.html など)
    suffix = f"_{args.label}" if args.label else ""
    img_path = args.output or os.path.join(args.output_dir, f"monthly_ops{suffix}.png")
    html_path = os.path.join(args.output_dir, f"monthly_ops{suffix}.html")
    csv_path = os.path.join(args.output_dir, f"monthly_stats{suffix}.csv")


    write_monthly_csv(data, players, all_months, csv_path)
    print(f"月別集計 CSV: {csv_path}")

    # PNG (matplotlib)
    if "png" in formats:
        try:
            plot(data, players, all_months, img_path, min_desc, team_games)
            print(f"PNG グラフ: {img_path}")

        except ImportError:
            print("\n[ERROR] matplotlib が未インストールです。"
                  "pip install matplotlib を実行してください。", file=sys.stderr)

    # HTML (Plotly, ホバー対応)
    if "html" in formats:
        try:
            plot_html(data, players, all_months, html_path, min_desc, team_games)
            print(f"HTML グラフ (ホバー対応): {html_path}")

        except ImportError:
            print("\n[ERROR] plotly が未インストールです。"
                  "pip install plotly を実行してください。", file=sys.stderr)

    return 0



if __name__ == "__main__":
    raise SystemExit(main())
