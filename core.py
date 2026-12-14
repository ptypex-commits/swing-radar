"""
단기 저점/고점 분석 엔진 (미래 데이터 미사용 원칙)

핵심 규칙: t일의 판단에는 t일 종가까지의 데이터만 사용한다.
- 피벗(저점/고점)은 오른쪽 k개 봉이 지나야 '확정'된다 → 신호는 확정일에 발생.
- 진입/청산은 신호 다음 날 시가.
"""
from __future__ import annotations
from dataclasses import dataclass, field
import numpy as np
import pandas as pd


# ───────────────────────── 지표 ─────────────────────────
def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    pc = df["Close"].shift(1)
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - pc).abs(), (df["Low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def adx(df: pd.DataFrame, n: int = 14) -> pd.Series:
    up = df["High"].diff()
    dn = -df["Low"].diff()
    plus_dm = np.where((up > dn) & (up > 0), up, 0.0)
    minus_dm = np.where((dn > up) & (dn > 0), dn, 0.0)
    a = atr(df, n)
    pdi = 100 * pd.Series(plus_dm, index=df.index).ewm(alpha=1 / n, adjust=False).mean() / a
    mdi = 100 * pd.Series(minus_dm, index=df.index).ewm(alpha=1 / n, adjust=False).mean() / a
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    return dx.ewm(alpha=1 / n, adjust=False).mean()


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    d = close.diff()
    g = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    l = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + g / l.replace(0, np.nan))


# ───────────────────────── 피벗 ─────────────────────────
def pivots(df: pd.DataFrame, k: int = 3) -> pd.DataFrame:
    """
    피벗 저점: i일 저가가 좌우 k개 봉의 저가보다 낮음.
    확정 시점은 i+k일 (오른쪽 k개 봉을 봐야 알 수 있으므로).
    반환: pivot_low/pivot_high (발생 봉 표시, 사후적으로만 알 수 있음),
          low_confirmed/high_confirmed (확정일에 True, 실시간으로 알 수 있음),
          confirmed_low_price/idx (확정일 행에 해당 피벗 가격·위치)
    """
    lo, hi = df["Low"].values, df["High"].values
    n = len(df)
    out = pd.DataFrame(index=df.index)
    pl = np.zeros(n, bool); ph = np.zeros(n, bool)
    lc = np.zeros(n, bool); hc = np.zeros(n, bool)
    lp = np.full(n, np.nan); hp = np.full(n, np.nan)
    for i in range(k, n - k):
        wl = lo[i - k:i + k + 1]
        if lo[i] == wl.min() and (wl == lo[i]).sum() == 1:
            pl[i] = True; lc[i + k] = True; lp[i + k] = lo[i]
        wh = hi[i - k:i + k + 1]
        if hi[i] == wh.max() and (wh == hi[i]).sum() == 1:
            ph[i] = True; hc[i + k] = True; hp[i + k] = hi[i]
    out["pivot_low"], out["pivot_high"] = pl, ph
    out["low_confirmed"], out["high_confirmed"] = lc, hc
    out["confirmed_low_price"], out["confirmed_high_price"] = lp, hp
    return out


# ───────────────────────── 장세 ─────────────────────────
def regime(df: pd.DataFrame, adx_th: float = 25) -> pd.Series:
    """'상승추세' / '하락추세' / '박스권'"""
    a = adx(df)
    ma20, ma60 = df["Close"].rolling(20).mean(), df["Close"].rolling(60).mean()
    r = pd.Series("박스권", index=df.index)
    trend = a >= adx_th
    r[trend & (ma20 > ma60)] = "상승추세"
    r[trend & (ma20 <= ma60)] = "하락추세"
    r[ma60.isna()] = "데이터부족"
    return r


# ───────────────────────── 신호 ─────────────────────────
@dataclass
class Params:
    k: int = 3                 # 피벗 확정에 필요한 오른쪽 봉 수 (클수록 늦지만 정확)
    adx_th: float = 25
    stop_atr: float = 0.5      # 손절 = 피벗저점 - stop_atr * ATR
    max_hold: int = 15         # 최대 보유일
    trail_atr: float = 2.0     # 트레일링 스톱: 보유 중 최고가 - trail_atr * ATR (0이면 미사용)
    allow_downtrend: bool = False  # 하락추세에서도 저점매수 허용?
    buy_fee: float = 0.00015   # 매수 수수료
    sell_fee: float = 0.00015  # 매도 수수료
    sell_tax: float = 0.0020   # 매도 거래세 (시장/연도별로 다름, 직접 확인 후 조정)
    slippage: float = 0.0005   # 편도 슬리피지


def build(df: pd.DataFrame, p: Params) -> pd.DataFrame:
    d = df[["Open", "High", "Low", "Close", "Volume"]].copy()
    d["ATR"] = atr(d)
    d["ADX"] = adx(d)
    d["RSI"] = rsi(d["Close"])
    d["MA20"] = d["Close"].rolling(20).mean()
    d["MA60"] = d["Close"].rolling(60).mean()
    d["regime"] = regime(d, p.adx_th)
    d = d.join(pivots(d, p.k))
    ok_regime = d["regime"].isin(["박스권", "상승추세"] + (["하락추세"] if p.allow_downtrend else []))
    # 매수 신호: 저점 확정 + 확정일 종가가 피벗저점 위 + 장세 필터
    d["buy_signal"] = d["low_confirmed"] & (d["Close"] > d["confirmed_low_price"]) & ok_regime
    d["sell_signal"] = d["high_confirmed"]
    d["blocked_signal"] = d["low_confirmed"] & ~ok_regime   # 장세 때문에 걸러진 신호
    return d


# ───────────────────────── 백테스트 ─────────────────────────
@dataclass
class Trade:
    signal_date: pd.Timestamp
    entry_date: pd.Timestamp
    entry: float
    stop: float
    pivot_date: pd.Timestamp
    pivot_price: float
    exit_date: pd.Timestamp | None = None
    exit: float | None = None
    reason: str = ""
    ret: float = 0.0
    days: int = 0
    regime: str = ""


def backtest(d: pd.DataFrame, p: Params) -> list[Trade]:
    """
    진입: 신호일 다음 날 시가. 손절/트레일링 레벨은 '전날까지' 정보로 정해짐.
    청산: 장중 손절(갭하락이면 시가), 고점확정·기간만료는 다음 날 시가.
    """
    trades: list[Trade] = []
    idx = d.index
    O, H, L = d["Open"].values, d["High"].values, d["Low"].values
    A = d["ATR"].values
    buy_cost = 1 + p.buy_fee + p.slippage
    sell_keep = 1 - p.sell_fee - p.sell_tax - p.slippage
    pos: Trade | None = None
    e_i = 0; peak = 0.0; trail = -np.inf

    def close(t: Trade, j: int, px: float, why: str):
        t.exit_date, t.exit, t.reason = idx[j], float(px), why
        t.ret = px * sell_keep / (t.entry * buy_cost) - 1
        t.days = j - e_i
        trades.append(t)

    n = len(d)
    i = 0
    while i < n:
        row = d.iloc[i]
        if pos is not None:
            lvl = max(pos.stop, trail)
            if L[i] <= lvl:
                close(pos, i, min(O[i], lvl), "손절" if lvl == pos.stop else "트레일링")
                pos = None; i += 1; continue
            peak = max(peak, H[i])
            if p.trail_atr > 0:
                trail = peak - p.trail_atr * A[i]
            held = i - e_i + 1
            if (row["sell_signal"] or held >= p.max_hold) and i + 1 < n:
                close(pos, i + 1, O[i + 1], "고점확정" if row["sell_signal"] else "기간만료")
                pos = None; i += 1; continue   # i+1일 시가에 청산, i+1일 신호는 다시 봄
        elif row["buy_signal"] and i + 1 < n:
            stop = row["confirmed_low_price"] - p.stop_atr * row["ATR"]
            if O[i + 1] > stop:
                pos = Trade(idx[i], idx[i + 1], float(O[i + 1]), float(stop),
                            idx[i - p.k], float(row["confirmed_low_price"]), regime=row["regime"])
                e_i = i + 1; peak = O[i + 1]; trail = -np.inf
        i += 1
    if pos is not None:
        j = n - 1
        pos.reason = "보유중"; pos.exit = float(d["Close"].iloc[j]); pos.exit_date = idx[j]
        pos.ret = pos.exit * sell_keep / (pos.entry * buy_cost) - 1
        pos.days = j - e_i
        trades.append(pos)
    return trades


def stats(trades: list[Trade]) -> dict:
    closed = [t for t in trades if t.reason != "보유중"]
    if not closed:
        return {"거래수": 0}
    r = np.array([t.ret for t in closed])
    eq = np.cumprod(1 + r)
    dd = (eq / np.maximum.accumulate(eq) - 1).min()
    wins, losses = r[r > 0], r[r <= 0]
    return {
        "거래수": len(r),
        "승률": (r > 0).mean(),
        "평균수익": wins.mean() if len(wins) else 0.0,
        "평균손실": losses.mean() if len(losses) else 0.0,
        "기대값(거래당)": r.mean(),
        "손익비": (wins.mean() / -losses.mean()) if len(wins) and len(losses) and losses.mean() < 0 else np.nan,
        "누적수익": eq[-1] - 1,
        "최대낙폭": dd,
        "평균보유일": np.mean([t.days for t in closed]),
    }


def hindsight_gap(d: pd.DataFrame, trades: list[Trade]) -> dict:
    """'사후적 저점'과 실제 진입가의 차이 = 확인 비용"""
    closed = [t for t in trades if t.reason != "보유중"]
    if not closed:
        return {}
    gaps = [t.entry / t.pivot_price - 1 for t in closed]
    return {"사후 저점 대비 진입가 괴리(평균)": float(np.mean(gaps))}


# ───────────────────────── 포지션 사이징 ─────────────────────────
def position_size(capital: float, risk_pct: float, entry: float, stop: float) -> dict:
    risk_amt = capital * risk_pct
    per_share = entry - stop
    if per_share <= 0:
        return {"수량": 0}
    qty = int(risk_amt // per_share)
    qty = min(qty, int(capital // entry))
    return {"수량": qty, "투입금액": qty * entry, "최대손실": qty * per_share,
            "비중": qty * entry / capital, "손절폭": per_share / entry}


def latest_status(d: pd.DataFrame, p: Params, lookback: int = 3) -> dict:
    """오늘 기준 상태 요약 (스캐너용)"""
    last = d.iloc[-1]
    recent = d.iloc[-lookback:]
    sig = recent[recent["buy_signal"]]
    status = "관망"
    if len(sig):
        status = "매수신호"
    elif recent["sell_signal"].any():
        status = "고점확정"
    elif recent["blocked_signal"].any():
        status = "저점(하락추세-보류)"
    out = {"종가": last["Close"], "장세": last["regime"], "RSI": round(last["RSI"], 1),
           "ADX": round(last["ADX"], 1), "상태": status}
    if len(sig):
        s = sig.iloc[-1]
        stop = s["confirmed_low_price"] - p.stop_atr * s["ATR"]
        out.update({"신호일": sig.index[-1].date(), "피벗저점": s["confirmed_low_price"], "손절가": round(stop)})
    return out
