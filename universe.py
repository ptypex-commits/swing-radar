"""시장 전체 종목 목록 (네이버 증권 모바일 API, 키 불필요).
ETF/ETN/스팩/우선주 제외. 거래대금·시가총액 정보 포함."""
from __future__ import annotations
import requests
import pandas as pd

URL = "https://m.stock.naver.com/api/stocks/marketValue/{mkt}?page={page}&pageSize=100"


def _num(s):
    try:
        return float(str(s).replace(",", ""))
    except ValueError:
        return float("nan")


def listing(markets=("KOSPI", "KOSDAQ")) -> pd.DataFrame:
    rows = []
    for mkt in markets:
        page = 1
        while True:
            r = requests.get(URL.format(mkt=mkt, page=page), timeout=10,
                             headers={"User-Agent": "Mozilla/5.0"})
            stocks = r.json().get("stocks", [])
            if not stocks:
                break
            for s in stocks:
                rows.append({
                    "code": s["itemCode"], "name": s["stockName"], "market": mkt,
                    "type": s.get("stockEndType"),
                    "close": _num(s["closePrice"]),
                    "chg": _num(s["fluctuationsRatio"]) / 100,
                    "value_mil": _num(s["accumulatedTradingValue"]),   # 거래대금(백만원)
                    "mcap_100m": _num(s["marketValue"]),               # 시가총액(억원)
                })
            page += 1
            if page > 40:
                break
    df = pd.DataFrame(rows).drop_duplicates("code")
    df = df[(df["type"] == "stock")
            & ~df["name"].str.contains("스팩|SPAC", regex=True)
            & df["code"].str.endswith("0")]          # 우선주(끝자리 5,7,9 등) 제외
    return df.reset_index(drop=True)
