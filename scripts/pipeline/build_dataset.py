#!/usr/bin/env python3
"""把原始数据整理成月度面板: 估值指标 + 总收益 + 无风险利率。"""

import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
OUT = DATA / "panel"
OUT.mkdir(exist_ok=True)
# 以“上一个完整自然月”为截止，避免把当前未走完的月份当成整月
END = pd.Timestamp.today().normalize().replace(day=1) - pd.Timedelta(days=1)


def last_trading_day_month(df, col="close"):
    s = df.set_index("date")[col].astype(float)
    s = s[s > 0]
    return s.resample("ME").last()


def load_csindex(code):
    rows = json.load(open(DATA / f"csindex_{code}.json"))
    df = pd.DataFrame(rows)
    df["date"] = pd.to_datetime(df["tradeDate"], format="%Y%m%d")
    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    return df[["date", "close", "peg"]]


def build_cn(name, price_code, tr_code, pe_file, pb_file, start, dy=True,
             total_return_proxy=None):
    if price_code:
        px = load_csindex(price_code)
        px_m = last_trading_day_month(px)
    else:
        pe0 = pd.DataFrame(json.load(open(pe_file))["data"])
        pe0["date"] = pd.to_datetime(pe0["date"])
        px_m = pe0.set_index("date")["close"].astype(float).resample("ME").last()
        px_m = px_m[px_m > 0]
    if tr_code:
        tr = load_csindex(tr_code)
        tr_s = tr.set_index("date")["close"].astype(float)
        tr_s = tr_s[tr_s > 0]
        tr_m = tr_s.resample("ME").last()
        daily = pd.DataFrame({
            "p": px.set_index("date")["close"].astype(float),
            "t": tr.set_index("date")["close"].astype(float),
        }).dropna()
        daily = daily[(daily > 0).all(axis=1)]
        div = (daily["t"] / daily["t"].shift(1)) / (daily["p"] / daily["p"].shift(1)) - 1
        div_m = ((1 + div.fillna(0)).rolling(252).apply(np.prod, raw=True) - 1).resample("ME").last() * 100
    else:
        tr_m = px_m * (1 + 0.006) ** ((px_m.index - px_m.index[0]).days / 365.25)
        div_m = pd.Series(np.nan, index=px_m.index)

    pe = pd.DataFrame(json.load(open(pe_file))["data"])
    pe["date"] = pd.to_datetime(pe["date"])
    pe_m = pe.set_index("date")[["addTtmPe", "addLyrPe", "close"]].astype(float).resample("ME").last()
    pe_m.columns = ["pe_ttm", "pe_lyr", "legu_close"]

    pb = pd.DataFrame(json.load(open(pb_file))["data"])
    pb["date"] = pd.to_datetime(pb["date"])
    pb_m = pb.set_index("date")["addPb"].astype(float).resample("ME").last().rename("pb")

    df = pd.concat([px_m.rename("price"), tr_m.rename("tr"), div_m.rename("dy"),
                    pe_m, pb_m], axis=1).sort_index()
    df = df[df.index >= pd.Timestamp(start)]
    df = df[df.index <= END]
    df["tr"] = df["tr"].ffill()
    df["ret"] = df["tr"].pct_change()
    df["pe_ttm"] = df["pe_ttm"].where(df["pe_ttm"] > 0)
    df["pe_lyr"] = df["pe_lyr"].where(df["pe_lyr"] > 0)
    df["pb"] = df["pb"].where(df["pb"] > 0)

    earnings = df["price"] / df["pe_ttm"]
    df["cape"] = df["price"] / earnings.rolling(120, min_periods=120).mean()
    df["cape"] = df["cape"].replace([np.inf, -np.inf], np.nan)

    y10 = build_cn_y10()
    df["y10"] = y10.reindex(df.index, method="ffill")
    df["ey"] = 100 / df["pe_ttm"]
    df["erp"] = df["ey"] - df["y10"]
    df["index"] = name
    df = df.reset_index()
    df.to_csv(OUT / f"cn_{name}.csv", index=False)
    print(name, df["date"].min().date(), df["date"].max().date(), len(df),
          "pe", df["pe_ttm"].first_valid_index())


def build_cn_y10():
    rp = pd.DataFrame(json.load(open(DATA / "legu_rp_hs300.json"))["data"])
    rp["date"] = pd.to_datetime(rp["date"])
    rp = rp.set_index("date")["riskPremium"].astype(float)
    pe = pd.DataFrame(json.load(open(DATA / "legu_pe_000300.SH.json"))["data"])
    pe["date"] = pd.to_datetime(pe["date"])
    pe = pe.set_index("date")["addTtmPe"].astype(float)
    both = pd.concat([rp.rename("rp"), pe.rename("pe")], axis=1).dropna()
    both["y10"] = 100 / both["pe"] - both["rp"]
    return both["y10"].resample("ME").last()


def build_us_sp500():
    df = pd.read_csv(DATA / "shiller_cape.csv", parse_dates=["Date"])
    df = df.rename(columns={"Date": "date", "SP": "price", "Dividends": "div",
                            "Earnings": "earnings", "CPI": "cpi", "GS10": "gs10",
                            "CAPE": "cape", "Real Total Return": "real_tr"})
    df = df.sort_values("date").set_index("date")
    df = df[df.index <= END]
    df = df[df["earnings"].notna()]
    df["pe_ttm"] = df["price"] / df["earnings"]
    df["dy"] = df["div"] / df["price"] * 100
    df["ey"] = 100 / df["pe_ttm"]
    df["erp"] = df["ey"] - df["gs10"]
    r_real = df["real_tr"].pct_change()
    r_nom = (1 + r_real) * (df["cpi"] / df["cpi"].shift(1)) - 1
    df["ret"] = r_nom
    df["tr"] = (1 + r_nom.fillna(0)).cumprod() * 100

    tb = load_tbill()
    df["rf"] = tb.reindex(df.index, method="ffill")
    fallback = (df["gs10"] / 100 - 0.01).clip(lower=0)
    df["cash_y"] = df["rf"].fillna(fallback)
    df["y10"] = df["gs10"] / 100
    df["index"] = "SP500"
    df = df.reset_index()
    df.to_csv(OUT / "us_SP500.csv", index=False)
    print("SP500", df["date"].min().date(), df["date"].max().date(), len(df))


def load_tbill():
    df = pd.read_csv(DATA / "treasury_yields.csv", parse_dates=["Date"])
    df = df.set_index("Date").sort_index()
    col = "3 Mo" if "3 Mo" in df.columns else "3 Mo"
    s = pd.to_numeric(df[col], errors="coerce") / 100
    return s.resample("ME").last()


def build_us_ndx():
    df = pd.read_csv(DATA / "ndx_pe_monthly.csv", parse_dates=["month"])
    df = df.rename(columns={"month": "date", "pe": "pe_ttm", "close": "price"})
    df = df.sort_values("date").set_index("date")
    df = df[df.index <= END]
    df["ret"] = df["price"].pct_change() + 0.007 / 12
    df["tr"] = (1 + df["ret"].fillna(0)).cumprod() * 100
    df["ey"] = 100 / df["pe_ttm"]
    sp = pd.read_csv(OUT / "us_SP500.csv", parse_dates=["date"]).set_index("date")
    df["y10"] = sp["y10"].reindex(df.index, method="ffill")
    df["erp"] = df["ey"] - df["y10"] * 100
    df["cash_y"] = sp["cash_y"].reindex(df.index, method="ffill")
    df["dy"] = 0.7
    cpi = sp["cpi"].reindex(df.index, method="ffill")
    earnings = df["price"] / df["pe_ttm"]
    real_earn = earnings / cpi
    df["cape"] = (df["price"] / cpi) / real_earn.rolling(120, min_periods=120).mean()
    df["index"] = "NDX"
    df = df.reset_index()
    df.to_csv(OUT / "us_NDX.csv", index=False)
    print("NDX", df["date"].min().date(), df["date"].max().date(), len(df))


if __name__ == "__main__":
    build_cn("SH50", "000016", "H00016", DATA / "legu_pe_000016.SH.json",
             DATA / "legu_pb_000016.SH.json", "2005-01-01")
    build_cn("CSI300", "000300", "H00300", DATA / "legu_pe_000300.SH.json",
             DATA / "legu_pb_000300.SH.json", "2005-01-01")
    build_cn("CSI500", "000905", "H00905", DATA / "legu_pe_000905.SH.json",
             DATA / "legu_pb_000905.SH.json", "2007-01-01")
    build_cn("CYB50", None, None, DATA / "legu_pe_399673.SZ.json",
             DATA / "legu_pb_399673.SZ.json", "2014-01-01", dy=False)
