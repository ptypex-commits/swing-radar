"""
국면 전환·보유종목 이상 알림 (상태 파일 없음: 매번 '전 거래일 vs 오늘'을 데이터로 직접 비교).

  python alert.py                  # 기본 기준
  python alert.py --preset 보수적   # 보수적 / 기본 / 민감
보유 종목: 환경변수 SWING_HOLDINGS(JSON) 또는 holdings.json (holdings.py 참고)
관심 종목: 환경변수 SWING_WATCH(JSON) — 국면 변화와 가격선 돌파/이탈 알림
  [{"code":"ORCL","name":"오라클","below":[92.27],"above":[112.39,120]}]
텔레그램(선택): TELEGRAM_TOKEN, TELEGRAM_CHAT_ID
"""
from __future__ import annotations
import argparse, json, os, warnings
import requests
warnings.filterwarnings("ignore")

from market import classify, load_index, summary, PRESETS, INDEX
from holdings import analyze, current_holdings

GOOD = {"바닥 다지기", "회복 시도", "강세장"}


def send(text: str):
    print(text)
    tok, chat = os.getenv("TELEGRAM_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if tok and chat:
        try:
            requests.post(f"https://api.telegram.org/bot{tok}/sendMessage",
                          data={"chat_id": chat, "text": text}, timeout=10)
        except Exception as e:
            print("텔레그램 전송 실패:", e)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--preset", default="기본")
    key = next(k for k in PRESETS if k.startswith(ap.parse_args().preset))
    rp = PRESETS[key]
    msgs, status = [], []

    for m in INDEX:
        d = classify(load_index(m, "2007-01-01"), rp)
        s = summary(d)
        prev, cur = d.regime.iloc[-2], d.regime.iloc[-1]
        status.append(f"{m} {cur}({s['지속일']}일)")
        if prev != cur:
            tag = "🟢" if cur in GOOD else "🔴"
            msgs.append(f"{tag} [시장] {m}: {prev} → {cur} (고점대비 {s['1년 고점 대비']:+.0%}, {d.index[-1]:%m/%d})")

    hold, src = current_holdings()
    if hold:
        H, port, _ = analyze(rp, hold)
        for _, r in H.iterrows():
            if r["전일 국면"] != r["종목 국면"]:
                msgs.append(f"🔁 [보유] {r['종목']}: {r['전일 국면']} → {r['종목 국면']}")
            if r["스톱 상태"] != "유지" and not r["전일 스톱 이탈"]:
                msgs.append(f"⚠️ [보유] {r['종목']}: 보유 스톱 이탈 (현재가 {r['현재가']:,.2f})")
            if str(r["바닥 패턴"]).startswith("박스 돌파") and not str(r["전일 바닥 패턴"]).startswith("박스 돌파"):
                msgs.append(f"🚀 [보유] {r['종목']}: 바닥 박스 돌파")
        status.append(f"보유 {len(H)}종목 · 스톱 전부 맞으면 {-port['스톱 전부 맞을 때 손실(원)'] / port['총평가(원)']:.1%}")
    else:
        status.append("보유 종목 정보 없음")

    for w in json.loads(os.getenv("SWING_WATCH", "[]") or "[]"):
        try:
            import FinanceDataReader as fdr
            df = fdr.DataReader(w["code"], "2015-01-01")[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"])
            d = classify(df, rp)
            prev_c, cur_c = df.Close.iloc[-2], df.Close.iloc[-1]
            prev_r, cur_r = d.regime.iloc[-2], d.regime.iloc[-1]
            nm, dt = w.get("name", w["code"]), f"{df.index[-1]:%m/%d}"
            if prev_r != cur_r:
                msgs.append(f"🔁 [관심] {nm}: {prev_r} → {cur_r} ({dt})")
            for lv in w.get("below", []):
                if prev_c >= lv > cur_c:
                    msgs.append(f"🔻 [관심] {nm}: {lv:,.2f} 이탈 (종가 {cur_c:,.2f}, {dt})")
                elif prev_c < lv <= cur_c:
                    msgs.append(f"↩️ [관심] {nm}: {lv:,.2f} 회복 (종가 {cur_c:,.2f}, {dt})")
            for lv in w.get("above", []):
                if prev_c <= lv < cur_c:
                    msgs.append(f"🔺 [관심] {nm}: {lv:,.2f} 돌파 (종가 {cur_c:,.2f}, {dt})")
                elif prev_c > lv >= cur_c:
                    msgs.append(f"↘️ [관심] {nm}: {lv:,.2f} 아래로 복귀 (종가 {cur_c:,.2f}, {dt})")
            status.append(f"{nm} {cur_c:,.2f} {cur_r}")
        except Exception as e:
            status.append(f"{w.get('name', w.get('code'))} 조회 실패({e.__class__.__name__})")

    head = f"📡 Swing Radar ({key})"
    if msgs:
        send(head + "\n" + "\n".join(msgs) + "\n— " + " / ".join(status))
    else:
        send(head + " 변화 없음\n— " + " / ".join(status))


if __name__ == "__main__":
    main()
