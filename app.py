import datetime as dt
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

from core import Params, build, backtest, stats, hindsight_gap, position_size, latest_status
from data import load_daily, load_names
from universe import listing
from scanner import fetch_many, scan, rule_report
from rules import RULES
from market import load_index, classify, summary, COLORS, ORDER, PRESETS, INDEX, flips_per_year
from holdings import HOLDINGS, analyze, current_holdings
from base_plan import BaseParams, detect, backtest_plans, current_plan

st.set_page_config(page_title="Swing Radar", layout="wide")

# Streamlit Cloud: 보유 종목은 앱 Secrets 의 SWING_HOLDINGS 로 주입 (저장소에는 없음)
try:
    import os as _os
    if "SWING_HOLDINGS" in st.secrets and not _os.getenv("SWING_HOLDINGS"):
        _os.environ["SWING_HOLDINGS"] = str(st.secrets["SWING_HOLDINGS"])
except Exception:
    pass

# ───────── 사이드바 ─────────
st.sidebar.title("Swing Radar")
watch = st.sidebar.text_area("관심종목 (코드, 줄바꿈/쉼표)", "005930\n000660\n005380\n035420\n035720\n373220")
codes = [c.strip() for c in watch.replace(",", "\n").splitlines() if c.strip()]
years = st.sidebar.slider("데이터 기간(년)", 1, 10, 5)
start = (dt.date.today() - dt.timedelta(days=365 * years)).isoformat()

with st.sidebar.expander("전략 파라미터", expanded=False):
    p = Params(
        k=st.slider("피벗 확정 봉 수 k", 1, 6, 3, help="클수록 신호가 늦지만 가짜 저점이 줄어듦"),
        adx_th=st.slider("추세 판정 ADX 기준", 15, 40, 25),
        stop_atr=st.slider("손절: 저점 - ATR ×", 0.0, 2.0, 0.5, 0.1),
        trail_atr=st.slider("트레일링: 최고가 - ATR × (0=끔)", 0.0, 5.0, 2.0, 0.5),
        max_hold=st.slider("최대 보유일", 3, 40, 15),
        allow_downtrend=st.checkbox("하락추세에서도 저점매수", False),
        sell_tax=st.number_input("매도 거래세(%)", 0.0, 1.0, 0.20, 0.01) / 100,
        buy_fee=st.number_input("수수료 편도(%)", 0.0, 0.5, 0.015, 0.005) / 100,
        slippage=st.number_input("슬리피지 편도(%)", 0.0, 1.0, 0.05, 0.01) / 100,
    )
    p.sell_fee = p.buy_fee

preset = st.sidebar.selectbox("국면 판정 기준", list(PRESETS), index=1,
                              help="보수적: 늦지만 덜 흔들림 / 민감: 빠르지만 자주 바뀜. '내 계좌' 탭에서 비교")
RP = PRESETS[preset]
capital = st.sidebar.number_input("계좌 금액(원)", 1_000_000, 10_000_000_000, 10_000_000, 1_000_000)
risk_pct = st.sidebar.slider("1회 거래 최대 손실(계좌 대비 %)", 0.25, 5.0, 1.0, 0.25) / 100


@st.cache_data(ttl=3600)
def names():
    return load_names()


@st.cache_data(ttl=600)
def get(code, start):
    return load_daily(code, start)


NM = names()
label = lambda c: f"{NM.get(c, c)} ({c})"

@st.cache_data(ttl=6 * 3600, show_spinner="종목 목록 불러오는 중(1분 내외)...")
def get_universe():
    return listing()


@st.cache_data(ttl=3600, show_spinner="시세 불러오는 중...")
def get_many(codes: tuple, start: str):
    return fetch_many(list(codes), start)


tab_acct, tab_mkt, tab_base, tab_rule, tab_scan, tab_chart, tab_bt = st.tabs(
    ["💼 내 계좌", "🧭 시장 국면", "🏗️ 바닥 패턴 계획", "🎯 내 규칙 스캐너", "📡 관심종목", "📈 차트", "🧪 백테스트"])


@st.cache_data(ttl=3600)
def raw_index(name):
    return load_index(name, "2007-01-01")


@st.cache_data(ttl=3600)
def _get_index(name, preset_name):
    return classify(raw_index(name), PRESETS[preset_name])


def get_index(name, preset_name=None):
    return _get_index(name, preset_name or preset)


@st.cache_data(ttl=1800, show_spinner="보유 종목 분석 중...")
def get_holdings(hold: tuple, preset_name: str):
    return analyze(PRESETS[preset_name], list(hold))


with tab_acct:
    _h, _src = current_holdings()
    st.caption(f"보유 종목 출처: **{_src}** — `python toss_sync.py` 로 토스에서 자동 갱신, 아래 표에서 임시 수정 가능.")
    hdf = st.data_editor(pd.DataFrame(_h or [("005930", "삼성전자", 0, 0, "KRW", "KOSPI")],
                                      columns=["코드", "이름", "수량", "평균단가", "통화", "비교지수"]),
                         num_rows="dynamic", use_container_width=True, hide_index=True,
                         column_config={"비교지수": st.column_config.SelectboxColumn(options=list(INDEX)),
                                        "통화": st.column_config.SelectboxColumn(options=["KRW", "USD"])})
    hold = tuple(tuple(x) for x in hdf.dropna().itertuples(index=False))
    H, port, C = get_holdings(hold, preset)
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("총 평가", f"{port['총평가(원)'] / 1e4:,.0f}만원")
    k2.metric("유효 종목 수", f"{port['유효 종목 수']:.1f}개", f"보유 {len(H)}종목", delta_color="off",
              help="상관관계를 반영한 '실제로 독립적인 베팅' 수")
    k3.metric("포트폴리오 연변동성", f"{port['포트폴리오 연변동성']:.0%}")
    k4.metric("스톱 전부 맞으면", f"-{port['스톱 전부 맞을 때 손실(원)'] / 1e4:,.0f}만원",
              f"{-port['스톱 전부 맞을 때 손실(원)'] / port['총평가(원)']:.1%}", delta_color="off")
    show = H[["종목", "현재가", "수익률", "비중", "종목 국면", "시장", "시장 국면", "1년고점 대비", "일변동폭(ATR%)",
              "스톱 상태", "보유 스톱", "스톱까지", "스톱 시 손실(원)", "바닥 패턴"]]
    st.dataframe(show.style.format({"현재가": "{:,.2f}", "수익률": "{:+.1%}", "비중": "{:.0%}", "1년고점 대비": "{:+.0%}",
                                    "일변동폭(ATR%)": "{:.1%}", "보유 스톱": "{:,.2f}", "스톱까지": "{:+.1%}",
                                    "스톱 시 손실(원)": "{:,.0f}"}),
                 use_container_width=True, hide_index=True)
    st.markdown("**보유 스톱** = max(최근 22일 최고종가 − 3ATR, 직전 확정저점 − 0.5ATR). "
                "이미 그 아래면 '이탈' 표시 후 현재가 − 2ATR로 재설정 — 이탈 자체가 보유 근거가 약해졌다는 신호.")
    cc1, cc2 = st.columns([1, 1])
    with cc1:
        st.subheader("상관관계 (최근 120일)")
        st.dataframe(C.style.background_gradient(cmap="Reds", vmin=0, vmax=1).format("{:.2f}"), use_container_width=True)
    with cc2:
        st.subheader("판정 기준 비교")
        rows = []
        for pn in PRESETS:
            for m in INDEX:
                d = get_index(m, pn)
                fwd = d.Close.shift(-60) / d.Close - 1
                g = pd.DataFrame({"f": fwd, "r": d.regime}).dropna().groupby("r").f.mean()
                rows.append({"기준": pn.split(" ")[0], "지수": m, "현재": d.regime.iloc[-1],
                             "전환/년": flips_per_year(d), "'바닥' 후 60일": g.get("바닥 다지기", np.nan),
                             "'약세' 후 60일": g.get("약세장", np.nan)})
        P = pd.DataFrame(rows)
        st.dataframe(P.style.format({"전환/년": "{:.0f}", "'바닥' 후 60일": "{:+.1%}", "'약세' 후 60일": "{:+.1%}"}),
                     use_container_width=True, hide_index=True)
        st.caption("좋은 기준 = '바닥' 판정 후 성과가 높고, 전환 횟수(헛신호)가 적은 것.")
    st.subheader("🔔 알림")
    st.code("python alert.py --preset 기본    # 장 마감 후 1회. 국면 전환·스톱 이탈·박스 돌파만 알림\n"
            "# 텔레그램: TELEGRAM_TOKEN, TELEGRAM_CHAT_ID 환경변수 설정 시 폰으로 전송", language="bash")

with tab_mkt:
    mname = st.radio("지수", list(INDEX), horizontal=True)
    mi = get_index(mname)
    sm = summary(mi)
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("현재 국면", sm["국면"], f"{sm['지속일']}일째", delta_color="off")
    c2.metric("1년 고점 대비", f"{sm['1년 고점 대비']:+.1%}")
    c3.metric("200일선 대비", f"{sm['200일선 대비']:+.1%}")
    c4.metric("50일선 대비", f"{sm['50일선 대비']:+.1%}")
    c5.metric("최근 저점 후", f"{sm['최근 저점 후 경과일']}일")
    yrs = st.slider("표시 기간(년)", 1, 19, 5, key="myrs")
    v = mi[mi.index >= mi.index[-1] - pd.Timedelta(days=365 * yrs)]
    f = go.Figure()
    f.add_trace(go.Scatter(x=v.index, y=v.Close, line=dict(color="#111", width=1.3), name=mname))
    f.add_trace(go.Scatter(x=v.index, y=v.MA50, line=dict(color="#f0a020", width=1), name="50일선"))
    f.add_trace(go.Scatter(x=v.index, y=v.MA200, line=dict(color="#8a63d2", width=1), name="200일선"))
    seg = (v.regime != v.regime.shift()).cumsum()
    for _, g in v.groupby(seg):
        f.add_vrect(x0=g.index[0], x1=g.index[-1], fillcolor=COLORS[g.regime.iloc[0]], opacity=0.18, line_width=0)
    f.update_layout(height=460, margin=dict(l=10, r=10, t=10, b=10), legend=dict(orientation="h"))
    st.plotly_chart(f, use_container_width=True)
    st.markdown(" ".join(f"<span style='background:{COLORS[k]};padding:2px 8px;border-radius:4px;margin-right:6px'>{k}</span>"
                         for k in ORDER), unsafe_allow_html=True)
    st.subheader("국면별: 그날 지수를 샀다면 n일 뒤")
    rows = []
    for h in (20, 60, 120):
        fwd = mi.Close.shift(-h) / mi.Close - 1
        g = pd.DataFrame({"r": fwd, "reg": mi.regime}).dropna().groupby("reg").r
        rows.append(pd.DataFrame({f"{h}일 평균": g.mean(), f"{h}일 상승확률": g.apply(lambda x: (x > 0).mean())}))
    tbl = pd.concat(rows, axis=1).reindex([o for o in ORDER])
    st.dataframe(tbl.style.format({c: ("{:+.1%}" if "평균" in c else "{:.0%}") for c in tbl.columns}),
                 use_container_width=True)
    with st.expander("판정 규칙"):
        st.markdown(__import__("market").__doc__)


with tab_base:
    st.caption("약세 이후 바닥을 찍고 저점을 높이며 횡보하는 종목 탐지 → 3가지 매매계획. 장 마감 후 사용 권장.")
    b1, b2, b3, b4 = st.columns(4)
    bp = BaseParams(drop=b1.slider("바닥 전 최소 하락폭", 0.10, 0.60, 0.25, 0.05),
                    max_box=b2.slider("박스 높이 상한", 0.10, 0.60, 0.35, 0.05),
                    min_age=b3.slider("바닥 후 최소 경과일", 5, 60, 15, 5))
    btopn = b4.number_input("거래대금 상위 N", 50, 2600, 400, 50, key="btopn")
    if st.button("🏗️ 바닥 패턴 스캔 + 과거 검증", type="primary"):
        u = get_universe()
        u = u.sort_values("value_mil", ascending=False).head(int(btopn))
        data = get_many(tuple(u.code), "2015-01-01")
        regs = {m: get_index(m).regime for m in ["KOSPI", "KOSDAQ"]}
        mk = dict(zip(u.code, u.market)); nmu = dict(zip(u.code, u.name))
        cur, hist = [], []
        prog = st.progress(0.0)
        for n_, (c, df) in enumerate(data.items()):
            d = detect(df, bp)
            for r in backtest_plans(d, bp):
                if not r["open"]:
                    r["시장국면"] = regs[mk.get(c, "KOSPI")].asof(r["entry_date"]); r["code"] = c
                    hist.append(r)
            cp = current_plan(d, bp, capital, risk_pct)
            if cp:
                cur.append({"종목": nmu.get(c, c), "코드": c, **cp})
            prog.progress((n_ + 1) / len(data))
        st.session_state["base"] = (pd.DataFrame(cur), pd.DataFrame(hist))
    if "base" in st.session_state:
        C, Hh = st.session_state["base"]
        k_reg = {m: get_index(m).regime.iloc[-1] for m in ["KOSPI", "KOSDAQ"]}
        st.info(f"지금 시장: KOSPI **{k_reg['KOSPI']}**, KOSDAQ **{k_reg['KOSDAQ']}** — 아래 과거 검증에서 이 국면의 성적을 먼저 보세요.")
        st.subheader(f"현재 패턴 진행 종목 {len(C)}개")
        if len(C):
            money = [c for c in C.columns if any(s in c for s in ["(L)", "(HL)", "(R)", "목표", "종가", "진입", "손절", "돌파가", "대기가"])]
            fm = {c: "{:,.0f}" for c in money}
            fm.update({"바닥전 하락": "{:.0%}", "A 손익비": "{:.1f}", "B 손익비": "{:.1f}"})
            st.dataframe(C.style.format(fm), use_container_width=True, hide_index=True)
            st.markdown("""
**계획 읽는 법**
- **A 바닥권 선취매**: 지금 가격에 진입, 최근 저점(HL) 아래 손절. 싸게 사지만 틀릴 확률이 높음.
- **B 박스 돌파**: 박스상단(R)을 거래량 실어 종가 돌파하면 진입. 비싸게 사지만 '횡보 끝'을 확인.
- **C 돌파 후 눌림**: 돌파 후 R 근처로 되돌아왔을 때 진입. 가장 확인이 많고 기회는 적음.
- 목표는 공통으로 R + 박스높이. 수량은 사이드바의 1회 최대손실 기준.""")
        if len(Hh):
            st.subheader("과거 검증: 계획 × 시장 국면")
            g = Hh.groupby(["plan", "시장국면"]).agg(거래수=("ret", "size"), 승률=("ret", lambda x: (x > 0).mean()),
                                                  평균수익=("ret", "mean"), 평균R=("R", "mean"),
                                                  목표도달=("reason", lambda x: (x == "목표").mean()))
            g = g[g.거래수 >= 20]
            st.dataframe(g.style.format({"승률": "{:.0%}", "평균수익": "{:+.2%}", "평균R": "{:+.2f}", "목표도달": "{:.0%}"})
                         .background_gradient(subset=["평균수익"], cmap="RdYlGn", vmin=-0.02, vmax=0.02),
                         use_container_width=True)
            st.warning("현재 거래대금 상위 종목만 대상이라 생존편향이 있습니다. 파라미터를 바꿔가며 결과가 크게 흔들리면 그 규칙은 믿기 어렵습니다.")


with tab_rule:
    st.caption("rules.py에 적힌 내 규칙으로 시장 전체를 훑습니다. 장 마감 후(일봉 확정 뒤) 쓰는 게 정확합니다.")
    c1, c2, c3, c4 = st.columns(4)
    mkts = c1.multiselect("시장", ["KOSPI", "KOSDAQ"], ["KOSPI", "KOSDAQ"])
    topn = c2.number_input("거래대금 상위 N종목", 50, 2600, 300, 50,
                           help="거래대금 적은 종목은 신호가 있어도 체결·슬리피지가 나쁩니다")
    min_mcap = c3.number_input("최소 시가총액(억원)", 0, 100000, 1000, 500)
    lookback = c4.number_input("최근 n거래일 내 충족", 1, 5, 1)
    keys = [r.key for r in RULES]
    nm_r = {r.key: r.name for r in RULES}
    active = st.multiselect("사용할 규칙", keys, keys, format_func=lambda k: nm_r[k])
    must = st.multiselect("반드시 충족 (필수 조건)", active, [k for k in ["not_downtrend"] if k in active],
                          format_func=lambda k: nm_r[k])
    min_hits = st.slider("필수 외 규칙 중 최소 충족 개수", 0, max(1, len(active) - len(must)), 1)
    with st.expander("규칙 설명"):
        for r in RULES:
            st.markdown(f"- **{r.name}** — {r.desc}")

    if st.button("🔍 스캔 실행", type="primary"):
        u = get_universe()
        u = u[u.market.isin(mkts) & (u.mcap_100m >= min_mcap)]
        u = u.sort_values("value_mil", ascending=False).head(int(topn))
        data = get_many(tuple(u.code), (dt.date.today() - dt.timedelta(days=365 * 4)).isoformat())
        rules_on = [r for r in RULES if r.key in active]
        res = scan(data, rules_on, must, min_hits, int(lookback))
        st.session_state["scan"] = (res, u, data, rules_on)

    if "scan" in st.session_state:
        res, u, data, rules_on = st.session_state["scan"]
        st.write(f"**{len(data)}개 종목 중 {len(res)}개 해당**")
        if len(res):
            info = u.set_index("code")[["name", "market", "mcap_100m"]]
            res = res.join(info, on="code").sort_values(["hits", "chg"], ascending=[False, False])
            show = res[["name", "code", "market", "hits", "matched", "close", "chg", "RSI", "regime", "ATR%", "mcap_100m"]]
            show.columns = ["종목", "코드", "시장", "충족수", "충족 규칙", "종가", "등락", "RSI", "장세", "일변동폭", "시총(억)"]
            st.dataframe(show.style.format({"종가": "{:,.0f}", "등락": "{:+.1%}", "RSI": "{:.0f}",
                                            "일변동폭": "{:.1%}", "시총(억)": "{:,.0f}"}),
                         use_container_width=True, hide_index=True)
            st.caption("차트 탭에서 보려면 코드를 사이드바 관심종목에 추가하세요.")
        st.subheader("📋 내 규칙의 과거 성적표")
        st.caption("규칙 충족일 다음 날 시가에 사서 n일 뒤 종가에 팔았다면 (왕복비용 0.28% 차감). "
                   "첫 줄 '기준선'보다 나아야 그 규칙이 의미가 있습니다.")
        if st.button("성적표 계산 (스캔한 종목 전체, 수십 초)"):
            st.session_state["report"] = rule_report(data, rules_on)
        if "report" in st.session_state:
            rep = st.session_state["report"]
            fmt = {c: ("{:+.2%}" if "평균" in c else "{:.0%}") for c in rep.columns if "일" in c}
            fmt["발생횟수"] = "{:,.0f}"
            st.dataframe(rep.style.format(fmt).background_gradient(
                subset=[c for c in rep.columns if "평균" in c], cmap="RdYlGn", vmin=-0.02, vmax=0.02),
                use_container_width=True)
            st.warning("주의: 종목군이 '현재' 거래대금 상위라서 과거에 상장폐지·몰락한 종목이 빠져 있습니다(생존편향). "
                       "실제 성과는 이 표보다 조금 나쁘다고 보세요.")

# ───────── 스캐너 ─────────
with tab_scan:
    st.caption("최근 3거래일 안에 확정된 신호. 신호는 '저점 확정일' 종가 기준 → 다음 날 시가 진입 가정.")
    rows = []
    for c in codes:
        try:
            d = build(get(c, start), p)
            s = latest_status(d, p)
            st_ = stats(backtest(d, p))
            s.update({"종목": label(c), "과거 기대값": st_.get("기대값(거래당)", np.nan), "과거 승률": st_.get("승률", np.nan)})
            if "손절가" in s:
                s.update({"추천수량": position_size(capital, risk_pct, s["종가"], s["손절가"])["수량"]})
            rows.append(s)
        except Exception as e:
            rows.append({"종목": label(c), "상태": f"오류: {e}"})
    df = pd.DataFrame(rows).set_index("종목")
    order = {"매수신호": 0, "고점확정": 1, "저점(하락추세-보류)": 2, "관망": 3}
    df = df.sort_values("상태", key=lambda s: s.map(order).fillna(9))
    st.dataframe(df.style.format({"과거 기대값": "{:+.2%}", "과거 승률": "{:.0%}", "종가": "{:,.0f}",
                                  "피벗저점": "{:,.0f}", "손절가": "{:,.0f}"}, na_rep="-"),
                 use_container_width=True)
    st.info("과거 기대값이 음수인 종목은 이 전략과 궁합이 안 맞는 종목입니다. 신호가 떠도 거르는 게 규칙.")

# ───────── 차트 ─────────
with tab_chart:
    code = st.selectbox("종목", codes, format_func=label)
    show_hind = st.checkbox("사후적 저점/고점 표시 (실시간으로는 알 수 없음)", True)
    d = build(get(code, start), p)
    view = d.iloc[-st.slider("표시 봉 수", 60, min(len(d), 1000), min(250, len(d))):]
    tr = [t for t in backtest(d, p) if t.entry_date >= view.index[0]]

    fig = make_subplots(rows=3, cols=1, shared_xaxes=True, row_heights=[0.65, 0.17, 0.18], vertical_spacing=0.02)
    fig.add_trace(go.Candlestick(x=view.index, open=view.Open, high=view.High, low=view.Low, close=view.Close,
                                 increasing_line_color="#e0383e", decreasing_line_color="#2f6fdb", name="가격"), 1, 1)
    for ma, col in [("MA20", "#f0a020"), ("MA60", "#8a63d2")]:
        fig.add_trace(go.Scatter(x=view.index, y=view[ma], line=dict(width=1, color=col), name=ma), 1, 1)
    if show_hind:
        pl, ph = view[view.pivot_low], view[view.pivot_high]
        fig.add_trace(go.Scatter(x=pl.index, y=pl.Low * 0.985, mode="markers", name="사후 저점",
                                 marker=dict(symbol="circle-open", size=9, color="gray")), 1, 1)
        fig.add_trace(go.Scatter(x=ph.index, y=ph.High * 1.015, mode="markers", name="사후 고점",
                                 marker=dict(symbol="circle-open", size=9, color="gray")), 1, 1)
    b, bl, s = view[view.buy_signal], view[view.blocked_signal], view[view.sell_signal]
    fig.add_trace(go.Scatter(x=b.index, y=b.Low * 0.97, mode="markers", name="매수신호(확정)",
                             marker=dict(symbol="triangle-up", size=12, color="#16a34a")), 1, 1)
    fig.add_trace(go.Scatter(x=bl.index, y=bl.Low * 0.97, mode="markers", name="보류(하락추세)",
                             marker=dict(symbol="triangle-up", size=10, color="#bbb")), 1, 1)
    fig.add_trace(go.Scatter(x=s.index, y=s.High * 1.03, mode="markers", name="고점확정",
                             marker=dict(symbol="triangle-down", size=11, color="#f97316")), 1, 1)
    for t in tr:
        col = "#16a34a" if t.ret > 0 else "#dc2626"
        fig.add_trace(go.Scatter(x=[t.entry_date, t.exit_date], y=[t.entry, t.exit], mode="lines",
                                 line=dict(color=col, width=2, dash="dot"), showlegend=False,
                                 hovertext=f"{t.reason} {t.ret:+.1%}"), 1, 1)
    reg_col = {"상승추세": "#16a34a", "하락추세": "#dc2626", "박스권": "#9ca3af", "데이터부족": "#eee"}
    fig.add_trace(go.Bar(x=view.index, y=view.ADX, marker_color=[reg_col[r] for r in view.regime],
                         name="ADX(색=장세)"), 2, 1)
    fig.add_hline(y=p.adx_th, line_dash="dash", row=2, col=1)
    fig.add_trace(go.Scatter(x=view.index, y=view.RSI, line=dict(color="#555", width=1), name="RSI"), 3, 1)
    for y in (30, 70):
        fig.add_hline(y=y, line_dash="dot", row=3, col=1)
    fig.update_layout(height=780, xaxis_rangeslider_visible=False, margin=dict(l=10, r=10, t=30, b=10),
                      legend=dict(orientation="h", y=1.04))
    fig.update_xaxes(rangebreaks=[dict(bounds=["sat", "mon"])])
    st.plotly_chart(fig, use_container_width=True)

    last = d.iloc[-1]
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("장세", last.regime)
    c2.metric("ATR(일 변동폭)", f"{last.ATR:,.0f}원", f"{last.ATR / last.Close:.1%}")
    c3.metric("RSI", f"{last.RSI:.0f}")
    c4.metric("ADX", f"{last.ADX:.0f}")

    st.subheader("포지션 계산기")
    cc1, cc2 = st.columns(2)
    entry = cc1.number_input("진입가", value=float(last.Close), step=100.0)
    # 기본 손절가 = 최근 확정 저점 - stop_atr * ATR
    rec = d[d.low_confirmed].tail(1)
    dflt_stop = float(rec.confirmed_low_price.iloc[0] - p.stop_atr * last.ATR) if len(rec) else float(last.Close - 2 * last.ATR)
    stop = cc2.number_input("손절가", value=float(round(dflt_stop)), step=100.0)
    ps = position_size(capital, risk_pct, entry, stop)
    if ps["수량"]:
        st.write(f"**{ps['수량']:,}주** · 투입 {ps['투입금액']:,.0f}원 (계좌의 {ps['비중']:.0%}) · "
                 f"손절 시 손실 {ps['최대손실']:,.0f}원 · 손절폭 {ps['손절폭']:.1%}")
    else:
        st.warning("손절가가 진입가보다 낮아야 합니다.")

# ───────── 백테스트 ─────────
with tab_bt:
    st.caption("신호 다음 날 시가 진입, 수수료·세금·슬리피지 반영. 미래 데이터 미사용.")
    allrows, alltr = [], []
    for c in codes:
        try:
            dd = build(get(c, start), p)
            t = backtest(dd, p)
            s = stats(t); s.update(hindsight_gap(dd, t))
            bh = dd.Close.iloc[-1] / dd.Close.iloc[60] - 1
            s.update({"종목": label(c), "단순보유 수익": bh})
            allrows.append(s)
            alltr += [dict(종목=label(c), **{k: getattr(x, k) for k in
                       ["signal_date", "entry_date", "entry", "stop", "exit_date", "exit", "reason", "ret", "days", "regime"]})
                      for x in t]
        except Exception as e:
            allrows.append({"종목": label(c), "오류": str(e)})
    res = pd.DataFrame(allrows).set_index("종목")
    pct = [c for c in ["승률", "평균수익", "평균손실", "기대값(거래당)", "누적수익", "최대낙폭",
                       "사후 저점 대비 진입가 괴리(평균)", "단순보유 수익"] if c in res]
    st.dataframe(res.style.format({**{c: "{:+.1%}" for c in pct}, "손익비": "{:.2f}", "평균보유일": "{:.1f}"},
                                  na_rep="-"), use_container_width=True)
    if alltr:
        T = pd.DataFrame(alltr)
        st.subheader("장세별 성과")
        g = T[T.reason != "보유중"].groupby("regime")["ret"].agg(["count", "mean", lambda r: (r > 0).mean()])
        g.columns = ["거래수", "평균수익", "승률"]
        st.dataframe(g.style.format({"평균수익": "{:+.2%}", "승률": "{:.0%}"}))
        st.subheader("청산 사유별")
        g2 = T[T.reason != "보유중"].groupby("reason")["ret"].agg(["count", "mean"])
        st.dataframe(g2.style.format({"mean": "{:+.2%}"}))
        with st.expander("전체 거래 내역"):
            st.dataframe(T.sort_values("entry_date", ascending=False).style.format({"ret": "{:+.2%}"}))
    st.markdown("""
**읽는 법**
- *사후 저점 대비 진입가 괴리* = 저점을 '확인'하는 데 낸 비용. 진짜 바닥보다 평균 몇 % 비싸게 샀는지.
- 기대값 = 승률 × 평균수익 + (1-승률) × 평균손실. **이게 음수면 아무리 신호가 그럴듯해도 쓰면 안 됨.**
- 파라미터를 바꿔서 기대값이 좋아지는 지점을 찾는 건 쉽다. 그게 과최적화다. 여러 종목에서 *동시에* 괜찮은 값을 고를 것.
""")
