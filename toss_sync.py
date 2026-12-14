"""
토스증권 오픈API → holdings.json 동기화.  ★ 내 PC에서 실행 (클라우드 X) ★

왜 PC에서?
  - 토스 오픈API는 '허용 IP'에 등록된 곳에서만 호출 가능 (WTS 설정 > Open API > 허용 IP 관리).
    클라우드는 IP가 고정이 아니라 막힘.
  - 키에 '조회 전용' 권한이 문서상 없음 → 주문 가능한 키를 클라우드에 두지 않는 게 안전.
  이 스크립트는 GET(조회)만 호출한다. 주문 API는 코드에 없다.

준비:
  1) 토스증권 PC웹(WTS) > 설정 > Open API 에서 client_id / client_secret 발급
  2) 같은 메뉴 '허용 IP 관리'에 내 PC 공인 IP 등록 (검색: "내 IP 확인")
  3) 이 폴더에 .env 파일 생성 (git에 안 올라감):
        TOSS_CLIENT_ID=발급받은값
        TOSS_CLIENT_SECRET=발급받은값
실행:
  python toss_sync.py          # holdings.json 갱신
  python toss_sync.py --push   # 갱신 + GitHub에 업로드 (클라우드 알림이 이걸 읽음)
"""
from __future__ import annotations
import argparse, json, pathlib, subprocess, sys, time
import requests

BASE = "https://openapi.tossinvest.com"
HERE = pathlib.Path(__file__).parent
TOKEN_CACHE = HERE / ".toss_token.json"   # 토큰 재사용 (새로 받으면 기존 토큰이 즉시 무효화되므로)
OUT = HERE / "holdings.json"


def env() -> dict:
    vals = {}
    f = HERE / ".env"
    if f.exists():
        for line in f.read_text("utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                vals[k.strip()] = v.strip()
    import os
    for k in ("TOSS_CLIENT_ID", "TOSS_CLIENT_SECRET"):
        vals.setdefault(k, os.getenv(k, ""))
    if not vals["TOSS_CLIENT_ID"] or not vals["TOSS_CLIENT_SECRET"]:
        sys.exit("❌ .env 에 TOSS_CLIENT_ID / TOSS_CLIENT_SECRET 를 넣어주세요.")
    return vals


def token(cfg: dict) -> str:
    if TOKEN_CACHE.exists():
        t = json.loads(TOKEN_CACHE.read_text())
        if t.get("expires_at", 0) > time.time() + 300:
            return t["access_token"]
    r = requests.post(f"{BASE}/oauth2/token", timeout=15, data={
        "grant_type": "client_credentials",
        "client_id": cfg["TOSS_CLIENT_ID"], "client_secret": cfg["TOSS_CLIENT_SECRET"]})
    if r.status_code == 403:
        sys.exit("❌ 403: 이 PC의 IP가 허용 IP에 없습니다. WTS > 설정 > Open API > 허용 IP 관리에 등록하세요.")
    r.raise_for_status()
    j = r.json()
    TOKEN_CACHE.write_text(json.dumps({"access_token": j["access_token"],
                                       "expires_at": time.time() + int(j.get("expires_in", 86400))}))
    return j["access_token"]


def get(path: str, tok: str, account: int | None = None, retry=True) -> dict:
    h = {"Authorization": f"Bearer {tok}"}
    if account is not None:
        h["X-Tossinvest-Account"] = str(account)
    r = requests.get(BASE + path, headers=h, timeout=15)
    if r.status_code == 401 and retry:          # 토큰 만료/무효 → 한 번만 재발급
        TOKEN_CACHE.unlink(missing_ok=True)
        return get(path, token(env()), account, retry=False)
    if r.status_code == 429:
        time.sleep(float(r.headers.get("Retry-After", 1)))
        return get(path, tok, account, retry)
    if r.status_code >= 400:
        sys.exit(f"❌ {path} 실패 {r.status_code}: {r.text[:300]}")
    j = r.json()
    return j.get("result", j)


def naver_market(code: str) -> str:
    try:
        j = requests.get(f"https://m.stock.naver.com/api/stock/{code}/basic", timeout=10).json()
        ex = j.get("stockExchangeType")
        return (ex.get("name") if isinstance(ex, dict) else ex) or "KOSPI"
    except Exception:
        return "KOSPI"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--push", action="store_true")
    args = ap.parse_args()
    cfg = env()
    tok = token(cfg)
    accts = get("/api/v1/accounts", tok)
    acct = next(a for a in accts if a.get("accountType") == "BROKERAGE")
    hold = get("/api/v1/holdings", tok, account=acct["accountSeq"])
    items = []
    for it in hold.get("items", []):
        kr = it.get("marketCountry") == "KR"
        items.append({
            "code": it["symbol"], "name": it["name"],
            "qty": float(it["quantity"]), "avg": float(it["averagePurchasePrice"]),
            "currency": it.get("currency", "KRW" if kr else "USD"),
            "market": naver_market(it["symbol"]) if kr else "US",
        })
    OUT.write_text(json.dumps({"updated": time.strftime("%Y-%m-%d %H:%M"), "items": items},
                              ensure_ascii=False, indent=1), "utf-8")
    print(f"✅ 보유 {len(items)}종목 저장 → {OUT.name}")
    for i in items:
        print(f"  {i['name']} {i['qty']:g}주 @ {i['avg']:,.2f} {i['currency']}")
    if args.push:
        for cmd in (["git", "pull", "--rebase", "-q"], ["git", "add", OUT.name],
                    ["git", "commit", "-qm", f"보유 종목 동기화 {time.strftime('%Y-%m-%d')}"], ["git", "push", "-q"]):
            r = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True)
            if r.returncode and "nothing to commit" not in r.stdout + r.stderr:
                print("git:", " ".join(cmd), r.stderr.strip()[:200])
        print("✅ GitHub 업로드 완료")


if __name__ == "__main__":
    main()
