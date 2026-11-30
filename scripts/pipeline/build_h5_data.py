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


def main():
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
        if last_date is None or df.index[-1] > last_date:
            last_date = df.index[-1]

        indices.append({
            "code": code,
            "name": name,
            "score": last[1],
            "zone": zone_name(last[1]),
            "pb": last[2],
            "pe": last[3],
            "pe_pct": round(float(scores["PE_TTM"].dropna().iloc[-1]), 1),
            "history": hist,
            "stats": {
                "低估": monthly_stats(df, low),
                "正常": monthly_stats(df, (s >= LO) & (s <= HI)),
                "高估": monthly_stats(df, s > HI),
            },
            "plan": plan_for(hist),
        })

    # 当前月标签是“月内最新收盘”，但 resample 的索引为月末，故取与今天的较小者
    updated = min(last_date, pd.Timestamp.today().normalize())
    payload = {
        "updated": updated.strftime("%Y-%m-%d"),
        "method": {
            "metric": "PB（市净率）十年百分位",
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
        print(f'{it["name"]:6s} {it["zone"]} score={it["score"]:.0f} '
              f'action={p["action"]} units={p["units"]} {detail}')


if __name__ == "__main__":
    main()
