"""시장 전체를 내 규칙으로 스캔 + 각 규칙의 과거 성적표."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import pandas as pd

from core import atr, adx, rsi, regime
from data import load_daily
from rules import RULES, Rule


def enrich(df: pd.DataFrame) -> pd.DataFrame:
    d = df.copy()
    c = d.Close
    for n in (5, 20, 60, 120):
        d[f"MA{n}"] = c.rolling(n).mean()
    d["ATR"], d["RSI"], d["ADX"] = atr(d), rsi(c), adx(d)
    sd = c.rolling(20).std()
    d["BB_mid"] = d.MA20
    d["BB_up"], d["BB_dn"] = d.MA20 + 2 * sd, d.MA20 - 2 * sd
    d["VOL_MA20"] = d.Volume.rolling(20).mean()
    d["regime"] = regime(d)
    return d


def evaluate(d: pd.DataFrame, rules: list[Rule]) -> pd.DataFrame:
    out = pd.DataFrame(index=d.index)
    for r in rules:
        try:
            out[r.key] = r.fn(d).fillna(False).astype(bool)
        except Exception:
            out[r.key] = False
    return out


def fetch_many(codes: list[str], start: str, workers: int = 12) -> dict[str, pd.DataFrame]:
    def one(c):
        try:
            return c, load_daily(c, start)
        except Exception:
            return c, None
    with ThreadPoolExecutor(workers) as ex:
        return {c: df for c, df in ex.map(one, codes) if df is not None and len(df) > 130}


def scan(data: dict[str, pd.DataFrame], rules: list[Rule], must: list[str], min_hits: int,
         lookback: int = 1) -> pd.DataFrame:
    """must: 반드시 충족해야 할 규칙. min_hits: 나머지 규칙 중 최소 몇 개.
    lookback: 최근 n거래일 안에 충족했으면 인정."""
    rows = []
    for code, df in data.items():
        d = enrich(df)
        ev = evaluate(d, rules).iloc[-lookback:].any()
        if not all(ev.get(k, False) for k in must):
            continue
        others = [r.key for r in rules if r.key not in must]
        hits = [k for k in others if ev[k]]
        if len(hits) < min_hits:
            continue
        last = d.iloc[-1]
        rows.append({"code": code, "hits": len(hits) + len(must),
                     "matched": ", ".join(r.name for r in rules if ev[r.key]),
                     "close": last.Close, "chg": last.Close / d.Close.iloc[-2] - 1,
                     "RSI": last.RSI, "regime": last.regime,
                     "ATR%": last.ATR / last.Close,
                     **{r.key: bool(ev[r.key]) for r in rules}})
    return pd.DataFrame(rows)


def rule_report(data: dict[str, pd.DataFrame], rules: list[Rule], horizons=(1, 3, 5, 10),
                cost: float = 0.0028) -> pd.DataFrame:
    """
    각 규칙이 과거에 충족된 날 → 다음 날 시가 매수, h일 뒤 종가 매도 했다면?
    비용(cost)은 왕복 수수료+세금+슬리피지 근사.
    '기준선'은 아무 날이나 샀을 때(무조건 매수)의 같은 통계 → 규칙이 이걸 이겨야 의미가 있음.
    """
    recs = {r.key: {h: [] for h in horizons} for r in rules}
    base = {h: [] for h in horizons}
    for df in data.values():
        d = enrich(df)
        ev = evaluate(d, rules)
        o = d.Open.shift(-1)                       # 다음날 시가 (평가용으로만 미래 사용)
        for h in horizons:
            fwd = d.Close.shift(-h) / o - 1 - cost  # 신호일 다음날 시가 진입, h일째 종가 청산
            valid = fwd.iloc[120:].dropna()
            base[h].append(valid.values)
            for r in rules:
                m = ev[r.key].reindex(valid.index).fillna(False)
                recs[r.key][h].append(valid[m].values)
    rows = []
    def summarize(name, desc, arrs):
        row = {"규칙": name, "설명": desc}
        for h in horizons:
            a = np.concatenate(arrs[h]) if arrs[h] else np.array([])
            row[f"{h}일 평균"] = a.mean() if len(a) else np.nan
            row[f"{h}일 승률"] = (a > 0).mean() if len(a) else np.nan
        row["발생횟수"] = len(np.concatenate(arrs[horizons[0]])) if arrs[horizons[0]] else 0
        return row
    rows.append(summarize("(기준선) 아무 날이나 매수", "규칙이 이걸 못 이기면 의미 없음", base))
    for r in rules:
        rows.append(summarize(r.name, r.desc, recs[r.key]))
    return pd.DataFrame(rows).set_index("규칙")
