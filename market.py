"""
① 시장 국면 판별 (지수 기준).

판정 규칙 (매일 그날까지의 데이터만 사용):
  강세장       : 종가 > 200일선, 50일선 > 200일선, 200일선 상승 중, 고점 대비 -10% 이내
  강세장 조정  : 200일선 위지만 50일선 아래 또는 고점 대비 -10~-20%
  약세 경고    : 200일선 아래로 내려왔지만 아직 50일선 > 200일선, 낙폭 -20% 이내
  약세장       : 고점 대비 -20% 이하 또는 (종가 < 200일선 & 50일선 < 200일선)
  바닥 다지기  : 약세장 조건이었으나 최근 저점이 20일 이상 안 깨지고, 종가 > 50일선
  회복 시도    : 약세장에서 종가가 200일선을 회복 (아직 50일선 < 200일선)
"""
from __future__ import annotations
from dataclasses import dataclass
import numpy as np
import pandas as pd
import FinanceDataReader as fdr

INDEX = {"KOSPI": "KS11", "KOSDAQ": "KQ11", "필라델피아반도체(SOX)": "^SOX", "나스닥": "IXIC"}


@dataclass
class RegimeParams:
    """국면 판정 기준. 프리셋은 PRESETS 참고."""
    fast: int = 50            # 단기 이평
    slow: int = 200           # 장기 이평
    bear_dd: float = 0.20     # 1년 고점 대비 이만큼 빠지면 약세장
    bull_dd: float = 0.10     # 고점 대비 이 이내여야 강세장
    base_days: int = 20       # 저점 후 이 기간 안 깨지면 바닥 다지기 후보
    memory: int = 120         # 최근 n일 안에 약세장이었으면 '바닥/회복' 판정 대상


PRESETS = {
    "보수적 (중장기 투자자)": RegimeParams(50, 200, 0.20, 0.10, 30, 150),
    "기본": RegimeParams(),
    "민감 (스윙·단타)": RegimeParams(20, 100, 0.15, 0.07, 10, 80),
}
ORDER = ["강세장", "강세장 조정", "약세 경고", "회복 시도", "바닥 다지기", "약세장"]
COLORS = {"강세장": "#16a34a", "강세장 조정": "#86efac", "회복 시도": "#fde047",
          "바닥 다지기": "#fb923c", "약세 경고": "#f9a8d4", "약세장": "#dc2626", "데이터부족": "#e5e7eb"}


def load_index(name: str, start: str = "2015-01-01") -> pd.DataFrame:
    return fdr.DataReader(INDEX.get(name, name), start)[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"])


def classify(df: pd.DataFrame, rp: RegimeParams | None = None) -> pd.DataFrame:
    rp = rp or RegimeParams()
    d = df.copy()
    c = d.Close
    # 이력이 짧은 종목(신규 ETF 등)은 장기이평을 60% 데이터만으로도 계산 (표시는 '짧은 이력')
    d["MA50"] = c.rolling(rp.fast).mean()
    d["MA200"] = c.rolling(rp.slow, min_periods=int(rp.slow * 0.6)).mean()
    d["MA200_up"] = d.MA200 > d.MA200.shift(20)
    d["HIGH252"] = d.High.rolling(252, min_periods=60).max()
    d["DD"] = c / d.HIGH252 - 1
    d["days_since_low"] = d.Low.rolling(120, min_periods=20).apply(lambda x: len(x) - 1 - np.argmin(x), raw=True)
    bear_cond = (d.DD <= -rp.bear_dd) | ((c < d.MA200) & (d.MA50 < d.MA200))
    was_bear = bear_cond.rolling(rp.memory, min_periods=1).max().astype(bool)
    reg = pd.Series("데이터부족", index=d.index, dtype=object)
    bull = (c > d.MA200) & (d.MA50 > d.MA200) & d.MA200_up & (d.DD > -rp.bull_dd)
    corr = (c > d.MA200) & ~bull & ~bear_cond
    reg[corr] = "강세장 조정"
    reg[bull] = "강세장"
    reg[(c <= d.MA200) & ~bear_cond] = "약세 경고"     # 200일선 이탈, 아직 이평 역배열 전
    reg[bear_cond] = "약세장"
    reg[was_bear & (d.days_since_low >= rp.base_days) & (c > d.MA50) & (c < d.MA200)] = "바닥 다지기"
    reg[was_bear & (c > d.MA200) & (d.MA50 < d.MA200)] = "회복 시도"
    reg[d.MA200.isna() | d.MA50.isna()] = "데이터부족"
    d["regime"] = reg
    return d


def flips_per_year(d: pd.DataFrame) -> float:
    r = d.regime[d.regime != "데이터부족"]
    if len(r) < 2:
        return float("nan")
    return float((r != r.shift()).sum() / (len(r) / 252))


def breadth(data: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """시장 폭: 종목들 중 60일선/200일선 위에 있는 비율 (지수가 소수 대형주에 끌려가는지 확인)"""
    a60, a200 = [], []
    for df in data.values():
        c = df.Close
        a60.append((c > c.rolling(60).mean()).where(c.rolling(60).mean().notna()))
        a200.append((c > c.rolling(200).mean()).where(c.rolling(200).mean().notna()))
    b = pd.DataFrame({"above60": pd.concat(a60, axis=1).mean(axis=1),
                      "above200": pd.concat(a200, axis=1).mean(axis=1)})
    return b


def summary(d: pd.DataFrame) -> dict:
    last = d.iloc[-1]
    # 현재 국면이 며칠째인가
    r = d.regime
    run = (r != r.shift()).cumsum()
    days = int((run == run.iloc[-1]).sum())
    return {"국면": last.regime, "지속일": days, "종가": last.Close,
            "200일선 대비": last.Close / last.MA200 - 1, "50일선 대비": last.Close / last.MA50 - 1,
            "1년 고점 대비": last.DD, "최근 저점 후 경과일": int(last.days_since_low)}
