#!/usr/bin/env python3
"""构建并验证 A 股指数估值红绿灯指标。

候选指标:
  - PE(TTM) 分位
  - PE(静态) 分位
  - PB 分位
  - ERP 分位(反向: ERP 高=便宜)
  - 组合: PE+PB / PE+PB+ERP / PB+ERP
分位窗口: 滚动 10 年、最少 5 年。
验证: 按分位分箱(低估<30 / 正常30-70 / 高估>70), 看未来 1 年/3 年总收益是否单调。
"""

from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "data" / "panel"
OUT = ROOT / "output"
OUT.mkdir(exist_ok=True)

INDICES = {
    "SH50": "上证50",
    "CSI300": "沪深300",
    "CSI500": "中证500",
    "CSI1000": "中证1000",
    "CYB50": "创业板50",
}


def load(idx):
    return pd.read_csv(PANEL / f"cn_{idx}.csv", parse_dates=["date"]).set_index("date")


def pct(s, window=120, min_obs=60):
    v = s.to_numpy(dtype=float)
    out = np.full(len(v), np.nan)
    for i in range(len(v)):
        lo = max(0, i - window + 1)
        h = v[lo:i + 1]
        h = h[~np.isnan(h)]
        if len(h) >= min_obs and not np.isnan(v[i]):
            out[i] = (h <= v[i]).mean() * 100
    return pd.Series(out, index=s.index)


def score_frame(df):
    out = pd.DataFrame(index=df.index)
    out["PE_TTM"] = pct(df["pe_ttm"])
    out["PE_LYR"] = pct(df["pe_lyr"])
    out["PB"] = pct(df["pb"])
    out["ERP_inv"] = 100 - pct(df["erp"])
    if df["dy"].notna().sum() > 60:
        out["DY_inv"] = 100 - pct(df["dy"])
    out["PE+PB"] = out[["PE_TTM", "PB"]].mean(axis=1)
    out["PE+PB+ERP"] = out[["PE_TTM", "PB", "ERP_inv"]].mean(axis=1)
    out["PB+ERP"] = out[["PB", "ERP_inv"]].mean(axis=1)
    if "DY_inv" in out.columns:
        out["PE+PB+DY"] = out[["PE_TTM", "PB", "DY_inv"]].mean(axis=1)
    return out


def zone(score):
    z = pd.Series(index=score.index, dtype=object)
    z[score < 30] = "低估"
    z[(score >= 30) & (score <= 70)] = "正常"
    z[score > 70] = "高估"
    return z


def validate(df, scores):
    tr = df["tr"]
    fwd1 = tr.shift(-12) / tr - 1
    fwd3 = tr.shift(-36) / tr - 1
    rows = []
    for name in scores.columns:
        s = scores[name]
        z = zone(s)
        for label in ["低估", "正常", "高估"]:
            mask = (z == label) & fwd1.notna()
            if mask.sum() == 0:
                continue
            rows.append(dict(metric=name, zone=label, n=int(mask.sum()),
                             fwd1=fwd1[mask].mean(), fwd1_med=fwd1[mask].median(),
                             win1=(fwd1[mask] > 0).mean(),
                             fwd3=fwd3[mask].mean() if fwd3[mask].notna().sum() else np.nan,
                             fwd3_med=fwd3[mask].median() if fwd3[mask].notna().sum() else np.nan))
    return pd.DataFrame(rows)


def summarize(val):
    rows = []
    for metric, g in val.groupby("metric", sort=False):
        d = g.set_index("zone")
        if not {"低估", "正常", "高估"}.issubset(d.index):
            continue
        rows.append(dict(
            metric=metric,
            low=d.loc["低估", "fwd1"], mid=d.loc["正常", "fwd1"], high=d.loc["高估", "fwd1"],
            spread=d.loc["低估", "fwd1"] - d.loc["高估", "fwd1"],
            low3=d.loc["低估", "fwd3"], mid3=d.loc["正常", "fwd3"], high3=d.loc["高估", "fwd3"],
            spread3=d.loc["低估", "fwd3"] - d.loc["高估", "fwd3"],
            n_low=int(d.loc["低估", "n"]), n_high=int(d.loc["高估", "n"]),
            mono1=d.loc["低估", "fwd1"] > d.loc["正常", "fwd1"] > d.loc["高估", "fwd1"],
            mono3=(d.loc["低估", "fwd3"] > d.loc["正常", "fwd3"] > d.loc["高估", "fwd3"])
            if d.loc[["低估", "正常", "高估"], "fwd3"].notna().all() else False,
        ))
    return pd.DataFrame(rows)


if __name__ == "__main__":
    all_sum = []
    all_val = []
    for idx, name in INDICES.items():
        df = load(idx)
        scores = score_frame(df)
        val = validate(df, scores)
        val["index"] = name
        all_val.append(val)
        s = summarize(val)
        s["index"] = name
        all_sum.append(s)
        print(f"\n===== {name} ({df.index.min().date()} ~ {df.index.max().date()})")
        print(s[["metric", "low", "mid", "high", "spread", "low3", "mid3", "high3",
                 "spread3", "n_low", "n_high", "mono1"]].round(3).to_string(index=False))
    pd.concat(all_val).to_csv(OUT / "indicator_validation_raw.csv", index=False)
    pd.concat(all_sum).to_csv(OUT / "indicator_validation.csv", index=False)
