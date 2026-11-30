#!/usr/bin/env python3
"""生成 H5 数据：PB 十年百分位红绿灯 + 定投计划。

信号：
  1) 估值红绿灯：PB 分位 <30 低估 / 30-70 正常 / >70 高估
  2) 定投计划：低估越跌越买，正常停投，高估连续 3 个月分批卖出
"""

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import indicator_research as ir

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data.json"
OUT_JS = OUT.with_suffix(".js")

SPEC = [
    ("SH50", "上证50", "000016"),
    ("CSI300", "沪深300", "000300"),
    ("CSI500", "中证500", "000905"),
    ("CYB50", "创业板50", "399673"),
]
LO, HI = 30, 70


def zone_name(s):
    if s < LO:
        return "低估"
    if s > HI:
        return "高估"
    return "正常"


def monthly_stats(df, mask):
    """每月观测统计（与原页面一致，存在重叠）。"""
    mask = mask.fillna(False)
    tr = df["tr"]
    fwd1 = tr.shift(-12) / tr - 1
    fwd3 = tr.shift(-36) / tr - 1
    m1 = mask & fwd1.notna()
    m3 = mask & fwd3.notna()
    n = int(m1.sum())
    return {
        "n": n,
        "fwd1": round(float(fwd1[m1].mean()), 4) if n else None,
        "win1": round(float((fwd1[m1] > 0).mean()), 4) if n else None,
        "fwd3": round(float(fwd3[m3].mean()), 4) if m3.sum() else None,
        "win3": round(float((fwd3[m3] > 0).mean()), 4) if m3.sum() else None,
    }


def plan_for(hist):
    """按最新 PB 分位给出本月定投/卖出动作。"""
    s = hist[-1][1]
    if s < 10:
        return {"action": "buy", "units": 3, "tier": "lt10"}
    if s < 20:
        return {"action": "buy", "units": 2, "tier": "10to20"}
    if s < LO:
        return {"action": "buy", "units": 1, "tier": "20to30"}
    if s <= HI:
        return {"action": "hold", "units": 0, "tier": "30to70"}
    stage = 0
    for h in reversed(hist):
        if h[1] > HI:
            stage += 1
        else:
            break
    stage = min(stage, 3)
    frac = {1: "1/3", 2: "1/2", 3: "清仓"}[stage]
    return {"action": "sell", "units": 0, "tier": "gt70",
            "sell_stage": stage, "sell_frac": frac}


DATA = ROOT / "data"
TODAY = pd.Timestamp.today().normalize()


def _fmtval(v):
    if v is None or pd.isna(v):
        return "—"
    if abs(v) >= 1000:
        return f"{v:,.0f}"
    if abs(v) >= 100:
        return f"{v:.1f}"
    return f"{v:.2f}"


def build_entry(name, code, metric, labels, v1_label, v2_label,
                score, v1, v2, tr, as_of):
    """通用条目：百分位打分 + 历史 + 区间统计 + 定投计划 + 展示用 hero。"""
    d = pd.DataFrame({"s": score, "v1": v1, "v2": v2}).dropna(subset=["s"])
    hist = []
    for dt, row in d.iterrows():
        v2v = None
        if v2 is not None and pd.notna(row.v2):
            v2v = round(float(row.v2), 2)
        v1v = round(float(row.v1), 2) if pd.notna(row.v1) else None
        hist.append([dt.strftime("%Y-%m"), round(float(row.s), 1), v1v, v2v])
    last = d.iloc[-1]
    hero = [
        {"label": v1_label, "value": _fmtval(last.v1)},
        {"label": v2_label, "value": _fmtval(last.v2) if v2 is not None else "—"},
        {"label": "10年分位", "value": f"{last.s:.0f}"},
    ]
    dfstats = pd.DataFrame({"tr": tr})
    low = score < LO
    return {
        "code": code,
        "name": name,
        "metric": metric,
        "labels": labels,
        "score": hist[-1][1],
        "zone": zone_name(hist[-1][1]),
        "as_of": as_of,
        "hero": hero,
        "history": hist,
        "stats": {
            "低估": monthly_stats(dfstats, low),
            "正常": monthly_stats(dfstats, (score >= LO) & (score <= HI)),
            "高估": monthly_stats(dfstats, score > HI),
        },
        "plan": plan_for(hist),
    }


def build_cn_indices():
    frames = {}
    for idx, name, code in SPEC:
        df = ir.load(idx)
        frames[idx] = (df, ir.score_frame(df))

    indices = []
    last_date = None
    for idx, name, code in SPEC:
        df, scores = frames[idx]
        s = scores["PB"]
        low = s < LO

        hist = []
        for dt, row in pd.DataFrame(
            {"s": s, "pb": df["pb"], "pe": df["pe_ttm"]}
        ).dropna().iterrows():
            hist.append([dt.strftime("%Y-%m"), round(float(row.s), 1),
                         round(float(row.pb), 2), round(float(row.pe), 2)])

        last = hist[-1]
        asof = min(df.index[-1], TODAY)
        if last_date is None or df.index[-1] > last_date:
            last_date = df.index[-1]

        pe_pct = round(float(scores["PE_TTM"].dropna().iloc[-1]), 1)
        hero = [
            {"label": "PB", "value": f"{last[2]:.2f}"},
            {"label": "PE(TTM)", "value": f"{last[3]:.1f}"},
            {"label": "PE 分位", "value": f"{pe_pct:.0f}"},
        ]
        indices.append({
            "code": code,
            "name": name,
            "metric": "PB",
            "labels": ["PB", "PE"],
            "score": last[1],
            "zone": zone_name(last[1]),
            "as_of": asof.strftime("%Y-%m-%d"),
            "hero": hero,
            "pb": last[2],
            "pe": last[3],
            "pe_pct": pe_pct,
            "history": hist,
            "stats": {
                "低估": monthly_stats(df, low),
                "正常": monthly_stats(df, (s >= LO) & (s <= HI)),
                "高估": monthly_stats(df, s > HI),
            },
            "plan": plan_for(hist),
        })
    return indices, last_date


def build_global_indices():
    out = []

    shiller = pd.read_csv(DATA / "shiller_cape.csv", parse_dates=["Date"])
    shiller = shiller.set_index("Date").sort_index()
    shiller = shiller[shiller.index <= TODAY]
    cape = pd.to_numeric(shiller["CAPE"], errors="coerce")
    sp_pe = (pd.to_numeric(shiller["SP"], errors="coerce")
             / pd.to_numeric(shiller["Earnings"], errors="coerce"))
    sp_tr = pd.to_numeric(shiller["Real Total Return"], errors="coerce")
    out.append(build_entry(
        "标普500", "SPX", "CAPE", ["PE", "CAPE"], "PE(TTM)", "CAPE",
        ir.pct(cape), sp_pe, cape, sp_tr,
        shiller.index[-1].strftime("%Y-%m")))

    ndx = pd.read_csv(DATA / "ndx_pe_monthly.csv", parse_dates=["month"])
    ndx = ndx.set_index("month").sort_index()
    ndx = ndx[ndx.index <= TODAY]
    ndx_pe = pd.to_numeric(ndx["pe"], errors="coerce")
    ndx_close = pd.to_numeric(ndx["close"], errors="coerce")
    ndx_tr = (1 + ndx_close.pct_change().fillna(0) + 0.007 / 12).cumprod()
    out.append(build_entry(
        "纳斯达克100", "NDX", "PE", ["PE", "点位"], "PE", "点位",
        ir.pct(ndx_pe), ndx_pe, ndx_close, ndx_tr,
        ndx.index[-1].strftime("%Y-%m")))

    gold = pd.read_csv(DATA / "gold_monthly.csv")
    gold["Date"] = pd.to_datetime(gold["Date"], format="%Y-%m")
    gold = gold.set_index("Date").sort_index()
    gold = gold[gold.index <= TODAY]
    g_price = pd.to_numeric(gold["Price"], errors="coerce")
    g_ret = g_price.pct_change(12) * 100
    out.append(build_entry(
        "黄金 XAUUSD", "XAUUSD", "价格", ["金价", "近1年%"], "金价(美元)", "近1年%",
        ir.pct(g_price), g_price, g_ret, g_price,
        gold.index[-1].strftime("%Y-%m")))
    return out


def main():
    cn, last_date = build_cn_indices()
    indices = cn + build_global_indices()

    # 顶部/页脚使用 A 股（每日）的更新时间
    updated = min(last_date, TODAY)
    payload = {
        "updated": updated.strftime("%Y-%m-%d"),
        "method": {
            "metric": "十年百分位",
            "window": "滚动 10 年，最少 5 年",
            "low": LO,
            "high": HI,
            "note": "百分位越高越贵；30 以下为低估，30-70 为正常，70 以上为高估。",
        },
        "indices": indices,
    }
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    OUT.write_text(text)
    OUT_JS.write_text("window.__VALUATION__=" + text + ";\n")
    print("wrote", OUT, OUT.stat().st_size, OUT_JS, OUT_JS.stat().st_size)
    for it in indices:
        p = it["plan"]
        detail = p.get("sell_frac", "")
        print(f'{it["name"]:10s} {it["metric"]:6s} {it["zone"]} '
              f'score={it["score"]:.0f} as_of={it["as_of"]} '
              f'action={p["action"]} units={p["units"]} {detail}')


if __name__ == "__main__":
    main()
