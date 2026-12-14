"""
내 계좌 보유 종목 점검.  ← HOLDINGS만 고쳐서 쓰면 된다.
평균단가는 토스 화면의 (평가금 - 평가손익) / 수량 으로 역산한 값.
"""
from __future__ import annotations
import numpy as np
import pandas as pd
import FinanceDataReader as fdr

from core import atr, pivots
from market import classify, RegimeParams, load_index
from base_plan import BaseParams, detect

# 보유 종목은 코드에 적지 않는다 (공개 저장소).
# 우선순위: 환경변수 SWING_HOLDINGS(JSON) → holdings.json(git 제외) → 빈 목록
# JSON 형식: [{"code":"005930","name":"삼성전자","qty":10,"avg":70000,"currency":"KRW","market":"KOSPI"}, ...]
#   market: KOSPI / KOSDAQ / US
HOLDINGS: list = []
USDKRW_CODE = "USD/KRW"

# 미국 종목을 어느 지수와 비교할지 (없으면 나스닥)
US_BENCH = {"SOXL": "필라델피아반도체(SOX)", "SOXX": "필라델피아반도체(SOX)", "SMH": "필라델피아반도체(SOX)",
            "SOXS": "필라델피아반도체(SOX)", "NVDA": "필라델피아반도체(SOX)"}


def _parse(items) -> list:
    out = []
    for i in items:
        m = i.get("market", "KOSPI")
        if m == "US":
            m = US_BENCH.get(i["code"], "나스닥")
        elif m not in ("KOSPI", "KOSDAQ"):
            m = "KOSPI"
        out.append((i["code"], i["name"], float(i["qty"]), float(i["avg"]), i.get("currency", "KRW"), m))
    return out


def current_holdings():
    import json, os, pathlib
    env = os.getenv("SWING_HOLDINGS")
    if env:
        j = json.loads(env)
        return _parse(j["items"] if isinstance(j, dict) else j), "예약 설정(SWING_HOLDINGS)"
    f = pathlib.Path(__file__).with_name("holdings.json")
    if f.exists():
        j = json.loads(f.read_text("utf-8"))
        return _parse(j["items"]), f"holdings.json {j.get('updated', '')}"
    return HOLDINGS, "없음 (holdings.json 또는 SWING_HOLDINGS 필요)"


def load(code: str, start="2015-01-01") -> pd.DataFrame:
    df = fdr.DataReader(code, start)[["Open", "High", "Low", "Close", "Volume"]]
    return df.dropna(subset=["Close"])


def usdkrw() -> float:
    try:
        return float(fdr.DataReader(USDKRW_CODE, "2026-01-01").Close.dropna().iloc[-1])
    except Exception:
        return 1400.0


def analyze(rp: RegimeParams | None = None, holdings=None) -> tuple[pd.DataFrame, dict, pd.DataFrame]:
    rp = rp or RegimeParams()
    if holdings is None:
        holdings, _ = current_holdings()
    fx = usdkrw()
    data, rows, mkt_cache = {}, [], {}
    def metrics(df):
        d = classify(df, rp)
        last = d.iloc[-1]
        a = atr(df).iloc[-1]
        chandelier = df.Close.iloc[-22:].max() - 3 * a                 # 최근 22일 최고 종가 - 3ATR
        pv = pivots(df, 3)
        lows = pv[pv.low_confirmed].confirmed_low_price
        swing = (lows.iloc[-1] - 0.5 * a) if len(lows) else np.nan     # 직전 확정 저점 - 0.5ATR
        stop = max(chandelier, swing) if not np.isnan(swing) else chandelier
        broken = stop >= last.Close
        if broken:
            stop = last.Close - 2 * a
        base_state = "-"
        if len(df) > 270:
            bd = detect(df, BaseParams())
            if bd.pattern.iloc[-10:].any():
                base_state = "박스 돌파" if last.Close > bd.box_top.iloc[-1] else "바닥 다지기(박스 안)"
            elif not np.isnan(bd.base_low.iloc[-1]):
                rng = bd.box_top.iloc[-1] / bd.base_low.iloc[-1] - 1
                base_state = (f"V자 반등(바닥 대비 +{last.Close / bd.base_low.iloc[-1] - 1:.0%})"
                              if rng > 0.35 else "패턴 미충족")
        return d, last, a, stop, broken, base_state

    for code, name, qty, avg, cur, mkt in holdings:
        df = load(code)
        data[name] = df
        d, last, a, stop, broken, base_state = metrics(df)
        _, plast, _, _, pbroken, pbase = metrics(df.iloc[:-1])      # 전 거래일 기준 (변화 감지용)
        mult = fx if cur == "USD" else 1.0
        if mkt not in mkt_cache:
            mkt_cache[mkt] = classify(load_index(mkt, "2007-01-01"), rp)
        m = mkt_cache[mkt].iloc[-1]
        short = " (짧은 이력)" if len(df) < 200 else ""
        rows.append({
            "종목": name, "코드": code, "현재가": last.Close, "평균단가": avg, "수익률": last.Close / avg - 1,
            "평가금(원)": qty * last.Close * mult, "종목 국면": last.regime + short, "전일 국면": plast.regime + short,
            "시장": mkt, "시장 국면": m.regime, "1년고점 대비": last.DD, "일변동폭(ATR%)": a / last.Close,
            "스톱 상태": "⚠️ 이미 이탈(재설정)" if broken else "유지", "전일 스톱 이탈": pbroken,
            "보유 스톱": stop, "스톱까지": stop / last.Close - 1,
            "스톱 시 손실(원)": qty * (last.Close - stop) * mult,
            "바닥 패턴": base_state, "전일 바닥 패턴": pbase, "이력(일)": len(df),
        })
    H = pd.DataFrame(rows)
    total = H["평가금(원)"].sum()
    H["비중"] = H["평가금(원)"] / total
    # 상관관계로 '실제 베팅 수' 계산
    R = pd.DataFrame({k: v.Close for k, v in data.items()}).pct_change().iloc[-120:]
    C = R.corr()
    w = H.set_index("종목")["비중"].reindex(C.index).values
    vol = R.std().values * np.sqrt(252)
    port_vol = float(np.sqrt(w @ (C.values * np.outer(vol, vol)) @ w))
    port = {"총평가(원)": total, "환율": fx, "스톱 전부 맞을 때 손실(원)": H["스톱 시 손실(원)"].sum(),
            "포트폴리오 연변동성": port_vol,
            "유효 종목 수": float(1 / (w @ C.values @ w / (w.sum() ** 2)) if w.sum() else np.nan)}
    return H, port, C.round(2)
