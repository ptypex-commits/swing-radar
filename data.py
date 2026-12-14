"""데이터 소스. 지금은 FinanceDataReader(무료, 키 불필요, 일봉).
토스증권/한국투자증권 오픈API를 붙일 땐 같은 형태(Open/High/Low/Close/Volume, DatetimeIndex)로
DataFrame을 돌려주는 함수를 추가하고 SOURCE만 바꾸면 된다."""
from __future__ import annotations
import pandas as pd
import FinanceDataReader as fdr


def load_daily(code: str, start: str) -> pd.DataFrame:
    df = fdr.DataReader(code, start)
    df = df[["Open", "High", "Low", "Close", "Volume"]].dropna()
    return df[df["Volume"] > 0]   # 거래정지일 제거


def load_names() -> dict[str, str]:
    try:
        lst = fdr.StockListing("KRX")
        return dict(zip(lst["Code"], lst["Name"]))
    except Exception:
        return {}
