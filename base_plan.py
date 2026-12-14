"""
② 약세장 → 바닥 → 상승 횡보(바닥 다지기) 패턴 탐지 + 3가지 매매계획 검증.

패턴 정의 (t일 기준, 과거 데이터만):
  - 하락: 바닥 L 이전 1년 고점 대비 L까지 -drop 이상 하락 (약세 맥락)
  - 바닥: 최근 W일 최저가 L이 min_age일 이상 전에 나왔고 그 뒤로 안 깨짐
  - 저점 상승: 최근 10일 최저 > 10~30일 전 최저 > L  (higher lows)
  - 횡보: 바닥 이후 박스 높이 (R/L-1) ≤ max_box
  - 상승 기울기: 20일선이 10일 전보다 높음
  - 아직 돌파 전: 종가 ≤ R (박스 상단)

매매계획
  A 바닥권 선취매 : 패턴 첫 확인 → 다음날 시가 진입. 손절 = 최근 저점(HL) - 0.5ATR
  B 박스 돌파     : 패턴 이후 30일 내 종가 > R & 거래량 1.3배 → 다음날 시가. 손절 = max(HL, R - 1.5ATR)
  C 돌파 후 눌림  : B 돌파 후 15일 내 저가가 R 근처(+2%)까지 내려왔다 종가 R 위 → 다음날 시가. 손절 = R - 1ATR
  공통: 목표 = R + 박스높이(H) (measured move). +1R 도달 시 손절을 본전으로. 최대 60일.
"""
from __future__ import annotations
from dataclasses import dataclass
import numpy as np
import pandas as pd
from core import atr


@dataclass
class BaseParams:
    W: int = 120          # 바닥 탐색 구간
    min_age: int = 15     # 바닥 후 최소 경과일
    drop: float = 0.25    # 바닥 전 하락폭 (지수는 0.15~0.2 권장)
    max_box: float = 0.35 # 박스 높이 상한
    vol_mult: float = 1.3
    max_hold: int = 60
    cost: float = 0.0028  # 왕복 비용


def detect(df: pd.DataFrame, p: BaseParams) -> pd.DataFrame:
    d = df.copy()
    H, L, C = d.High.values, d.Low.values, d.Close.values
    n = len(d)
    d["ATR"] = atr(d)
    d["MA20"] = d.Close.rolling(20).mean()
    d["VOL_MA20"] = d.Volume.rolling(20).mean()
    cols = {k: np.full(n, np.nan) for k in ["base_low", "base_age", "hl", "box_top", "pre_high", "drop"]}
    pat = np.zeros(n, bool)
    ma20 = d.MA20.values
    for t in range(260, n):
        w0 = t - p.W + 1
        iL = w0 + int(np.argmin(L[w0:t + 1]))
        age = t - iL
        if age < p.min_age:
            continue
        Lv = L[iL]
        pre_high = H[max(0, iL - 252):iL + 1].max()
        drop = Lv / pre_high - 1
        R = H[iL:t + 1].max()
        hl_recent = L[t - 9:t + 1].min()
        hl_prev = L[t - 29:t - 9].min()
        cols["base_low"][t], cols["base_age"][t], cols["hl"][t] = Lv, age, hl_recent
        cols["box_top"][t], cols["pre_high"][t], cols["drop"][t] = R, pre_high, drop
        if (drop <= -p.drop and hl_recent > hl_prev > Lv * 1.0 and R / Lv - 1 <= p.max_box
                and ma20[t] > ma20[t - 10] and C[t] <= R and C[t] > Lv * 1.03):
            pat[t] = True
    for k, v in cols.items():
        d[k] = v
    d["pattern"] = pat
    return d


def _simulate(d, i_sig, entry_px_idx, stop, target, p):
    """i_sig 신호 → entry_px_idx일 시가 진입. 반환 dict or None"""
    O, H, L = d.Open.values, d.High.values, d.Low.values
    e = entry_px_idx
    entry = O[e]
    if entry <= stop or entry >= target:
        return None
    risk = entry - stop
    cur_stop = stop
    for j in range(e, min(len(d), e + p.max_hold)):
        if L[j] <= cur_stop:
            px = min(O[j], cur_stop); why = "본전" if cur_stop >= entry else "손절"; break
        if H[j] >= target:
            px = max(O[j], target); why = "목표"; break
        if H[j] >= entry + risk:      # +1R 도달 → 본전 스톱
            cur_stop = max(cur_stop, entry)
    else:
        j = min(len(d) - 1, e + p.max_hold - 1)
        if j < e + p.max_hold - 1:
            return {"open": True, "entry_date": d.index[e], "entry": entry, "stop": stop, "target": target}
        px = d.Close.values[j]; why = "기간만료"
    ret = px / entry - 1 - p.cost
    return {"open": False, "signal_date": d.index[i_sig], "entry_date": d.index[e], "exit_date": d.index[j],
            "entry": entry, "stop": stop, "target": target, "exit": px, "reason": why,
            "ret": ret, "R": (px - entry) / risk - p.cost * entry / risk, "days": j - e + 1}


def backtest_plans(d: pd.DataFrame, p: BaseParams) -> list[dict]:
    out = []
    n = len(d)
    pat = d.pattern.values
    A = d.ATR.values; C = d.Close.values; Lo = d.Low.values; V = d.Volume.values; VM = d.VOL_MA20.values
    last_A = -999
    i = 0
    while i < n - 1:
        if pat[i] and not pat[i - 1] and i - last_A > 20:    # 새 패턴 시작
            last_A = i
            R, Hh, hl = d.box_top.iat[i], d.box_top.iat[i] - d.base_low.iat[i], d.hl.iat[i]
            tgt = R + Hh
            # Plan A
            r = _simulate(d, i, i + 1, hl - 0.5 * A[i], tgt, p)
            if r: out.append({"plan": "A 바닥권 선취매", **r})
            # Plan B / C: 30일 내 돌파
            for k in range(i + 1, min(n - 1, i + 31)):
                if Lo[k] < d.base_low.iat[i]:      # 바닥 깨지면 무효
                    break
                if C[k] > R and V[k] >= p.vol_mult * VM[k]:
                    stopB = max(hl, R - 1.5 * A[k])
                    r = _simulate(d, k, k + 1, stopB, tgt, p)
                    if r: out.append({"plan": "B 박스 돌파", **r})
                    for m in range(k + 1, min(n - 1, k + 16)):
                        if C[m] < R * 0.97:   # 돌파 실패
                            break
                        if Lo[m] <= R * 1.02 and C[m] >= R * 0.99:
                            r = _simulate(d, m, m + 1, R - 1.0 * A[m], tgt, p)
                            if r: out.append({"plan": "C 돌파 후 눌림", **r})
                            break
                    break
        i += 1
    return out


def current_plan(d: pd.DataFrame, p: BaseParams, capital: float, risk_pct: float) -> dict | None:
    """지금 패턴 진행 중(또는 최근 10일 내 패턴→돌파)인 종목의 구체 계획"""
    recent = d.iloc[-10:]
    if not recent.pattern.any():
        return None
    i = np.where(d.pattern.values)[0][-1]
    row, last = d.iloc[i], d.iloc[-1]
    R, Lv, hl, a = row.box_top, row.base_low, row.hl, last.ATR
    Hh = R - Lv
    tgt = R + Hh
    phase = "박스 돌파" if last.Close > R else "바닥 다지기(박스 안)"
    def size(entry, stop):
        if entry <= stop: return 0
        return int(min(capital * risk_pct // (entry - stop), capital // entry))
    stopA = hl - 0.5 * a
    stopB = max(hl, R - 1.5 * a)
    return {"단계": phase, "바닥(L)": Lv, "최근저점(HL)": hl, "박스상단(R)": R, "목표(R+H)": tgt,
            "바닥전 하락": row["drop"], "바닥후 경과일": int(row.base_age) + (len(d) - 1 - i), "종가": last.Close,
            "A 진입≈": last.Close, "A 손절": stopA, "A 손익비": (tgt - last.Close) / max(last.Close - stopA, 1e-9),
            "A 수량": size(last.Close, stopA),
            "B 돌파가": R, "B 손절": stopB, "B 손익비": (tgt - R) / max(R - stopB, 1e-9), "B 수량": size(R, stopB),
            "C 대기가": R * 1.01, "C 손절": R - a}
