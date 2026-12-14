"""
내 판단 규칙 모음.  ← 여기만 고치면 된다.

규칙 = (이름, 설명, 함수). 함수는 지표가 붙은 일봉 DataFrame d를 받아
'그날 종가 기준으로 조건 충족 여부'를 True/False Series로 돌려준다.
반드시 그날까지의 데이터만 쓸 것 (shift(-1) 같은 미래 참조 금지).

d에 들어있는 컬럼: Open High Low Close Volume, MA5 MA20 MA60 MA120,
 ATR RSI ADX BB_mid BB_up BB_dn VOL_MA20, regime('상승추세'/'하락추세'/'박스권')
"""
from dataclasses import dataclass
from typing import Callable
import numpy as np
import pandas as pd


@dataclass
class Rule:
    key: str
    name: str
    desc: str
    fn: Callable[[pd.DataFrame], pd.Series]


def _down_days(c: pd.Series) -> pd.Series:
    """연속 하락일 수"""
    down = (c.diff() < 0).astype(int)
    return down.groupby((down == 0).cumsum()).cumsum()


RULES: list[Rule] = [
    Rule("rsi_rebound", "RSI 과매도 탈출",
         "RSI가 30 아래로 갔다가 오늘 30 위로 회복",
         lambda d: (d.RSI > 30) & (d.RSI.shift(1) <= 30)),

    Rule("bb_reclaim", "볼린저 하단 복귀",
         "어제 종가가 볼린저 하단 아래, 오늘 종가는 하단 위",
         lambda d: (d.Close.shift(1) < d.BB_dn.shift(1)) & (d.Close > d.BB_dn)),

    Rule("ma20_pullback", "20일선 눌림목",
         "상승추세(20>60일선)에서 저가가 20일선을 터치하고 종가는 20일선 위",
         lambda d: (d.MA20 > d.MA60) & (d.Low <= d.MA20 * 1.005) & (d.Close > d.MA20)),

    Rule("hammer", "망치형 캔들",
         "아래꼬리가 몸통의 2배 이상, 윗꼬리는 짧음, 최근 5일 하락 후",
         lambda d: ((d[["Open", "Close"]].min(axis=1) - d.Low) >= 2 * np.maximum((d.Close - d.Open).abs(), d.Close * 0.002))
                   & ((d.High - d[["Open", "Close"]].max(axis=1)) <= np.maximum((d.Close - d.Open).abs(), d.Close * 0.003))
                   & (d.Close.shift(1) < d.Close.shift(6))),

    Rule("selloff_dryup", "하락 후 거래량 고갈",
         "4일 이상 연속하락 뒤, 오늘 거래량이 20일 평균의 60% 이하",
         lambda d: (_down_days(d.Close).shift(1) >= 4) & (d.Volume < d.VOL_MA20 * 0.6)),

    Rule("bull_engulf_vol", "거래량 실린 장악형 양봉",
         "어제 음봉을 오늘 양봉이 감싸고, 거래량이 20일 평균의 1.5배 이상",
         lambda d: (d.Close.shift(1) < d.Open.shift(1)) & (d.Close > d.Open)
                   & (d.Open <= d.Close.shift(1)) & (d.Close >= d.Open.shift(1))
                   & (d.Volume >= d.VOL_MA20 * 1.5)),

    Rule("gap_down_recover", "갭하락 후 회복",
         "시가가 전일 종가보다 2% 이상 낮게 시작했지만 종가는 전일 종가 위",
         lambda d: (d.Open < d.Close.shift(1) * 0.98) & (d.Close > d.Close.shift(1))),

    Rule("not_downtrend", "[필터] 하락추세 아님",
         "ADX 기준 하락추세가 아닌 종목만",
         lambda d: d.regime != "하락추세"),
]

RULE_MAP = {r.key: r for r in RULES}
