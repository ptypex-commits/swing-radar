"""
국면 전환·보유종목 이상 알림.  장 마감 후 하루 1번 실행하면 된다.

  python alert.py                 # 콘솔 출력
  python alert.py --preset 보수적  # 판정 기준 프리셋 선택 (보수적/기본/민감)

텔레그램으로 받으려면 환경변수 TELEGRAM_TOKEN, TELEGRAM_CHAT_ID 설정 (봇파더에서 무료 발급).
실행 예약:  윈도우 '작업 스케줄러' 또는 mac/리눅스 crontab
  13 16 * * 1-5  cd ~/swing-radar && python alert.py --preset 기본
상태는 alert_state.json 에 저장되어 '바뀐 것'만 알린다.
"""
from __future__ import annotations
import argparse, json, os, pathlib, warnings
import requests
warnings.filterwarnings("ignore")

from market import classify, load_index, summary, PRESETS, INDEX
from holdings import analyze

STATE = pathlib.Path(__file__).with_name("alert_state.json")
GOOD = {"바닥 다지기", "회복 시도", "강세장"}


def send(text: str):
    tok, chat = os.getenv("TELEGRAM_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    print(text)
    if tok and chat:
        try:
            requests.post(f"https://api.telegram.org/bot{tok}/sendMessage",
                          data={"chat_id": chat, "text": text}, timeout=10)
        except Exception as e:
            print("텔레그램 전송 실패:", e)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--preset", default="기본")
    args = ap.parse_args()
    key = next(k for k in PRESETS if k.startswith(args.preset))
    rp = PRESETS[key]
    prev = json.loads(STATE.read_text("utf-8")) if STATE.exists() else {}
    now, msgs = {}, []

    for m in INDEX:
        s = summary(classify(load_index(m, "2007-01-01"), rp))
        now[f"mkt:{m}"] = s["국면"]
        old = prev.get(f"mkt:{m}")
        if old and old != s["국면"]:
            tag = "🟢" if s["국면"] in GOOD else "🔴"
            msgs.append(f"{tag} [시장] {m}: {old} → {s['국면']} (고점대비 {s['1년 고점 대비']:+.0%})")

    H, port, _ = analyze(rp)
    for _, r in H.iterrows():
        k = f"hold:{r['코드']}"
        now[k] = r["종목 국면"]
        now[k + ":stop"] = r["스톱 상태"]
        old = prev.get(k)
        if old and old != r["종목 국면"]:
            msgs.append(f"🔁 [보유] {r['종목']}: {old} → {r['종목 국면']}")
        if r["스톱 상태"] != "유지" and prev.get(k + ":stop") == "유지":
            msgs.append(f"⚠️ [보유] {r['종목']}: 보유 스톱 이탈 (현재가 {r['현재가']:,.2f})")
        if str(r["바닥 패턴"]).startswith("박스 돌파") and prev.get(k + ":base") != "박스 돌파":
            msgs.append(f"🚀 [보유] {r['종목']}: 바닥 박스 돌파")
        now[k + ":base"] = "박스 돌파" if str(r["바닥 패턴"]).startswith("박스 돌파") else "-"

    head = f"📡 Swing Radar ({key})"
    if not prev:
        lines = [f"{k.split(':',1)[1]}: {v}" for k, v in now.items() if k.startswith("mkt:")]
        send(head + " 첫 실행 — 현재 상태 저장\n" + "\n".join(lines))
    elif msgs:
        send(head + "\n" + "\n".join(msgs))
    else:
        print(head, "변화 없음")
    STATE.write_text(json.dumps(now, ensure_ascii=False, indent=1), "utf-8")


if __name__ == "__main__":
    main()
