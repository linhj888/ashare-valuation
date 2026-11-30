#!/usr/bin/env python3
"""抓取美股 / A 股指数估值与价格数据。

数据源:
  - S&P 500 月度估值/总收益: Shiller ie_data 的 GitHub 镜像(2026-11 更新)
  - Nasdaq 100 月度 PE: worldperatio 快照(经 GitHub)
  - 美债收益率: 美国财政部 daily treasury yield curve
  - A 股指数 PE/PB/风险溢价: 乐咕乐股 API
  - A 股指数收盘价与全收益指数: 中证指数官网 index-perf
"""

import hashlib
import json
import re
import time
from datetime import date
from pathlib import Path

import pandas as pd
import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
DATA.mkdir(exist_ok=True)

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36")
HEADERS = {"User-Agent": UA}

LEGU_SYMBOLS = {
    "上证50": "000016.SH",
    "沪深300": "000300.SH",
    "中证500": "000905.SH",
    "创业板50": "399673.SZ",
}
LEGU_RP = {"hs300": "hs300"}
CSINDEX_CODES = ["000016", "H00016", "000300", "H00300", "000905", "H00905"]


def _download(url, name, tries=4):
    last = None
    for _ in range(tries):
        try:
            r = requests.get(url, headers=HEADERS, timeout=60)
            if r.ok and len(r.content) > 500:
                (DATA / name).write_bytes(r.content)
                print(name, len(r.content))
                return
            last = r.status_code
        except Exception as exc:  # noqa: BLE001
            last = exc
        time.sleep(5)
    raise RuntimeError(f"download failed {name}: {last}")


def fetch_shiller():
    _download("https://raw.githubusercontent.com/ukavlie/"
              "Shiller-PE-Ratio/main/data/shiller_cape.csv",
              "shiller_cape.csv")


def fetch_ndx():
    _download("https://raw.githubusercontent.com/ndaly111/StockFinances/"
              "main/data/ndx_pe_monthly_worldperatio.csv",
              "ndx_pe_monthly.csv")


def fetch_gold():
    _download("https://raw.githubusercontent.com/datasets/gold-prices/"
              "main/data/monthly.csv",
              "gold_monthly.csv")


def fetch_treasury(start_year=1990):
    frames = []
    for year in range(start_year, date.today().year + 1):
        url = ("https://home.treasury.gov/resource-center/data-chart-center/"
               f"interest-rates/daily-treasury-rates.csv/{year}/all"
               f"?type=daily_treasury_yield_curve&field_tdr_date_value={year}"
               "&page&_format=csv")
        try:
            r = requests.get(url, headers=HEADERS, timeout=30)
            if r.ok and "Date" in r.text[:200]:
                frames.append(pd.read_csv(pd.io.common.StringIO(r.text)))
                print("treasury", year, len(r.content))
            else:
                print("treasury skip", year, r.status_code)
        except Exception as exc:
            print("treasury fail", year, exc)
        time.sleep(0.3)
    if frames:
        df = pd.concat(frames, ignore_index=True)
        df["Date"] = pd.to_datetime(df["Date"])
        df = df.sort_values("Date").drop_duplicates("Date")
        df.to_csv(DATA / "treasury_yields.csv", index=False)
        print("treasury rows", len(df), df["Date"].min(), df["Date"].max())


def legu_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    r = s.get("https://legulegu.com/stockdata/hs300-ttm-lyr",
              headers=HEADERS, timeout=30)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "lxml")
    csrf = soup.find("meta", attrs={"name": "_csrf"})["content"]
    h = dict(HEADERS)
    h["X-CSRF-Token"] = csrf
    return s, h


def fetch_legu():
    token = hashlib.md5(date.today().isoformat().encode()).hexdigest()
    s, h = legu_session()
    for name, code in LEGU_SYMBOLS.items():
        for endpoint, tag in [("index-basic-pe", "pe"), ("index-basic-pb", "pb")]:
            out = DATA / f"legu_{tag}_{code}.json"
            if out.exists():
                continue
            r = s.get(f"https://legulegu.com/api/stockdata/{endpoint}",
                      params={"token": token, "indexCode": code},
                      headers=h, timeout=40)
            print("legu", name, endpoint, r.status_code, len(r.text))
            if r.ok and r.text.startswith("{"):
                out.write_text(r.text)
            time.sleep(3)
    for code in LEGU_RP:
        out = DATA / f"legu_rp_{code}.json"
        if out.exists():
            continue
        r = s.get(f"https://legulegu.com/api/stockdata/risk-premium/{code}",
                  params={"token": token}, headers=h, timeout=40)
        print("legu rp", code, r.status_code, len(r.text))
        if r.ok and r.text.startswith("{"):
            out.write_text(r.text)
        time.sleep(3)


def fetch_csindex():
    for code in CSINDEX_CODES:
        out = DATA / f"csindex_{code}.json"
        if out.exists():
            continue
        url = "https://www.csindex.com.cn/csindex-home/perf/index-perf"
        params = {"indexCode": code, "startDate": "20031231",
                  "endDate": date.today().strftime("%Y%m%d")}
        try:
            r = requests.get(url, params=params, headers=HEADERS, timeout=40)
            rows = r.json().get("data") or []
            print("csindex", code, r.status_code, len(rows))
            if rows:
                out.write_text(json.dumps(rows, ensure_ascii=False))
        except Exception as exc:
            print("csindex fail", code, exc)
        time.sleep(0.5)


if __name__ == "__main__":
    fetch_csindex()
    fetch_legu()
    fetch_shiller()
    fetch_ndx()
    fetch_gold()
