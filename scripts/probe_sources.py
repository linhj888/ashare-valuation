"""云端可达性探针：验证 A股数据源能否从 GitHub Actions(境外 IP) 抓取。

只读验证，不写任何文件。成功返回 0，任一源失败返回 1。
"""
import hashlib
import sys
from datetime import date

import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    )
}


def probe_legu():
    print("== legulegu ==")
    s = requests.Session()
    s.headers.update(HEADERS)
    page = s.get("https://legulegu.com/stockdata/hs300-ttm-lyr",
                 headers=HEADERS, timeout=30)
    print("page", page.status_code, len(page.content))
    if not page.ok:
        return False
    csrf_tag = BeautifulSoup(page.text, "html.parser").find(
        "meta", attrs={"name": "_csrf"})
    if csrf_tag is None:
        print("FAIL: no _csrf meta on page")
        return False
    token = hashlib.md5(date.today().isoformat().encode()).hexdigest()
    h = dict(HEADERS)
    h["X-CSRF-Token"] = csrf_tag["content"]
    ok = True
    for ep in ("index-basic-pe", "index-basic-pb"):
        r = s.get("https://legulegu.com/api/stockdata/" + ep,
                  params={"token": token, "indexCode": "000300.SH"},
                  headers=h, timeout=40)
        good = r.ok and r.text.startswith("{") and len(r.text) > 200
        print("api", ep, r.status_code, len(r.text),
              "OK" if good else "FAIL", r.text[:90].replace("\n", " "))
        ok = ok and good
    return ok


def probe_csindex():
    print("== csindex ==")
    r = requests.get(
        "https://www.csindex.com.cn/csindex-home/perf/index-perf",
        params={"indexCode": "H00300", "startDate": "20240101",
                "endDate": date.today().strftime("%Y%m%d")},
        headers=HEADERS, timeout=40)
    rows = []
    try:
        rows = r.json().get("data") or []
    except Exception as exc:  # noqa: BLE001
        print("parse fail", exc)
    good = r.ok and len(rows) > 0
    print("perf", r.status_code, len(r.text), "rows", len(rows),
          "OK" if good else "FAIL", r.text[:90].replace("\n", " "))
    return good


if __name__ == "__main__":
    a = probe_legu()
    b = probe_csindex()
    print("RESULT legu_ok=%s csindex_ok=%s" % (a, b))
    sys.exit(0 if (a and b) else 1)
