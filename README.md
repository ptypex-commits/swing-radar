# Swing Radar — 국내주식 단기 저점/고점 분석 도구 (개인용)

## 실행
```bash
pip install finance-datareader streamlit plotly pandas numpy
streamlit run app.py
```

## 원칙
1. **미래 데이터 금지**: 저점은 오른쪽 k개 봉이 지나야 확정 → 신호는 확정일에만 뜬다. 진입은 다음 날 시가.
2. **장세 필터**: ADX + 이평 배열로 상승추세/하락추세/박스권 판별. 하락추세의 저점매수는 기본 차단.
3. **비용 반영**: 수수료·거래세·슬리피지. 거래세율은 연도/시장별로 다르니 사이드바에서 맞출 것.
4. **사이징 > 진입**: 1회 손실을 계좌의 n%로 고정해 수량 계산.

## 파일
- `core.py` 지표·피벗·장세·신호·백테스트·사이징 (UI 없음, 테스트 가능)
- `data.py` 데이터 소스 (현재 FinanceDataReader 일봉)
- `app.py` Streamlit 화면: 스캐너 / 차트 / 백테스트

## 다음 단계 (증권사 API)
토스증권 오픈API(2026.8 정식 출시, REST) 또는 한국투자증권 Open API를 `data.py`에 추가하면
분봉·실시간 시세, 계좌 연동, 조건주문이 가능. **자동주문은 백테스트 기대값이 충분히 쌓인 뒤에** 붙일 것.

## 토스 보유종목 자동 동기화 (내 PC)
흐름: **내 PC** `toss_sync.py` (토스 API 조회 → holdings.json → GitHub) → **클라우드 알림** (평일 16:13, holdings.json 읽음)

1. 토스증권 PC웹(WTS) > 설정 > Open API → client_id / client_secret 발급
2. 같은 메뉴 **허용 IP 관리**에 내 PC 공인 IP 등록
3. 이 폴더에 `.env` 생성 (git에 안 올라감)
   ```
   TOSS_CLIENT_ID=...
   TOSS_CLIENT_SECRET=...
   ```
4. `pip install -r requirements.txt` 후 `python toss_sync.py` 로 테스트
5. 윈도우 작업 스케줄러에 `run_sync.bat` 등록 (평일 15:50)

키는 PC에만 둔다. 이 스크립트는 조회(GET)만 하며 주문 코드는 없다.
