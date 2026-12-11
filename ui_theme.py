"""auto-spec 화면 디자인: 색과 CSS (규칙 설명은 DESIGN.md).

app.py에서 분리한 파일입니다. 색을 바꾸면 DESIGN.md와 .streamlit/config.toml(primaryColor)도 함께 고칩니다.
"""
import re

# 모노크롬(Zinc 회색 단계) + 딥 차콜 액션 색. 색은 기능에만: 빨강 = 마감 임박, 초록 = 지원 완료.
# ACCENT만 바꾸면 버튼·선택 표시 색이 함께 바뀜 (.streamlit/config.toml의 primaryColor도 같이)
ACCENT = "#18181B"     # 메인 액션 (분석 버튼, 선택된 메뉴)
ACCENT_BG = "#F4F4F5"  # 액션 색의 옅은 배경
TEXT = "#09090B"       # 제목·핵심 값
TEXT2 = "#3F3F46"      # 본문 내용
MUTED = "#71717A"      # 라벨·보조 글자
FAINT = "#A1A1AA"      # 아주 약한 글자 (배지 등)
BG = "#FFFFFF"         # 본문 배경
SIDEBAR = "#FAFAFA"    # 사이드바 배경
CELL = "#FAFAFA"       # 요약 카드 배경
HOVER = "#F4F4F5"      # 마우스 올림, 스위치 트랙
BORDER = "#E4E4E7"     # 기본 테두리
STRONG = "#D4D4D8"     # 버튼 테두리
SUBTLE = "#F4F4F5"     # 섹션 안 구분선
LINK = "#2563EB"       # 본문 안 링크만 파란색 (눌리는 글자라는 걸 알 수 있게)
URGENT = "#E11D48"     # 마감 임박 (로즈 레드)
URGENT_BG = "#FFF1F2"
URGENT_BORDER = "#FFE4E6"
SOON = "#B45309"       # 일주일 안 마감 (호박색)
CLOSED = "#A1A1AA"     # 마감 지남
DONE = "#059669"       # 지원 완료 (에메랄드)
DONE_BG = "#ECFDF5"


# ── 화면 스타일(CSS) ───────────────────────────────────────────
# UI 수정은 주로 여기(CSS)와 아래 render_* 함수들에서 하면 됩니다.
PAGE_CSS = f"""
    <style>
    html, body, [data-testid="stAppViewContainer"], .stMarkdown, button, input, textarea {{
        font-family: "Pretendard Variable", Pretendard, -apple-system, BlinkMacSystemFont, system-ui,
                     "Segoe UI", "Noto Sans KR", "Malgun Gothic", sans-serif;
        letter-spacing: -0.015em; -webkit-font-smoothing: antialiased; }}
    button, a, summary, [role="radio"] {{ cursor: pointer; }}
    /* 윗줄(Streamlit 헤더)은 투명하게만: 휴대폰에서 사이드바 여는 버튼이 여기 있어서 숨기면 안 됨 */
    header[data-testid="stHeader"] {{ background: transparent; }}
    .block-container {{ padding-top: 1.2rem; padding-bottom: 4rem; max-width: 1180px; }}
    .muted {{ color: {MUTED}; }}
    .small {{ font-size: 0.85rem; }}
    hr {{ border-color: {BORDER} !important; }}

    /* 로고: 넓은 화면은 사이드바에, 휴대폰(사이드바가 접힘)은 본문 위에 */
    .brand {{ display: flex; align-items: baseline; gap: 0.7rem; margin-bottom: 0.6rem; flex-wrap: wrap; }}
    .brand .mark {{ width: 34px; height: 34px; flex: none; align-self: center; }}
    .brand .brand-text {{ display: flex; flex-direction: column; gap: 0; }}
    .brand.side {{ align-items: center; gap: 0.6rem; margin: 0 0 0.1rem 0.35rem; }}
    .brand.side .logo {{ font-size: 1.2rem; line-height: 1.2; }}
    .brand.side .tagline {{ font-size: 0.76rem; }}
    .brand.main {{ align-items: center; gap: 0.6rem; }}
    .brand.main .brand-text {{ flex-direction: row; align-items: baseline; gap: 0.7rem; }}
    /* 사이드바 위쪽 빈칸(접기 버튼 « 자리)으로 로고를 끌어올림: 접기 버튼은 오른쪽이라 겹치지 않음 */
    @media (min-width: 768px) {{ .st-key-logo_side {{ margin-top: -2.6rem; }} }}
    @media (min-width: 768px) {{ .st-key-logo_main {{ display: none; }} }}
    /* 로고 클릭: 카드처럼 투명 버튼을 로고 전체에 덮음 */
    [class*="st-key-logo_"] {{ position: relative; gap: 0; width: fit-content; cursor: pointer; }}
    [class*="st-key-logo_"] .stElementContainer {{ position: static !important; }}
    [class*="st-key-logo_"] .stButton {{ position: absolute; inset: 0; z-index: 2; width: auto !important; }}
    [class*="st-key-logo_"] .stButton button {{ width: 100%; height: 100%; opacity: 0; cursor: pointer; }}
    [class*="st-key-logo_"]:hover .logo {{ opacity: 0.75; }}
    .brand .logo {{ font-size: 1.5rem; font-weight: 700; letter-spacing: -0.02em; color: {TEXT}; }}
    .brand .logo span {{ color: {ACCENT}; }}
    .brand .tagline {{ color: {MUTED}; font-size: 0.92rem; }}
    .toolbar-label {{ padding-top: 0.45rem; font-weight: 500; color: {TEXT}; }}

    .section-title {{ font-size: 1rem; font-weight: 700; margin: 0 0 0.4rem; color: {TEXT}; }}

    /* 왼쪽 사이드바 (노션처럼 옅은 회색, 폭 고정) */
    section[data-testid="stSidebar"] {{ background: {SIDEBAR}; border-right: 1px solid {BORDER}; }}
    @media (min-width: 768px) {{
        section[data-testid="stSidebar"][data-collapsed="false"] {{ width: 248px !important; min-width: 248px !important; }}
        /* 접으면 자리도 비워서 본문이 왼쪽 끝까지 넓어지게 (전에는 248px 빈칸이 남았음) */
        section[data-testid="stSidebar"][data-collapsed="true"] {{ width: 0 !important; min-width: 0 !important; }}
        body:has(section[data-testid="stSidebar"][data-collapsed="true"]) .st-key-logo_main {{ display: flex; }} }}
    section[data-testid="stSidebar"] [data-testid="stSidebarContent"] {{ padding-top: 0; }}
    section[data-testid="stSidebar"] [data-testid="stSidebarUserContent"] {{ padding-top: 0.2rem; }}
    section[data-testid="stSidebar"] [data-testid="stVerticalBlock"] {{ gap: 0.5rem; }}
    /* Streamlit 글 상자는 아래 여백이 -16px라 다음 줄과 겹침 → 사이드바에서는 0으로 */
    section[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] {{ margin-bottom: 0; }}
    [class*="st-key-nav"] + [class*="st-key-nav"] {{ margin-top: -0.4rem; }}  /* 메뉴 줄끼리는 촘촘하게 */
    .nav-title {{ font-size: 0.74rem; font-weight: 600; color: {MUTED}; margin: 0.6rem 0 0 0.35rem; }}
    [class*="st-key-nav"] {{ gap: 0; }}
    [class*="st-key-nav"] button {{ justify-content: flex-start; border: none; background: transparent;
        min-height: 1.85rem; padding: 0.15rem 0.6rem; color: {TEXT}; }}
    /* 메뉴 앞 상태 점: 전체(회색) · 마감 임박(빨강) · 지원 예정(파랑) · 지원 완료(초록) · 마감(옅은 회색) */
    [class*="st-key-nav"] button p::before {{ content: ""; display: inline-block; width: 7px; height: 7px;
        border-radius: 50%; margin: 0 0.6rem 0.1rem 0; vertical-align: middle; background: {MUTED}; }}
    [class*="st-key-nav_1"] button p::before, [class*="st-key-navsel_1"] button p::before {{ background: {URGENT}; }}
    [class*="st-key-nav_2"] button p::before, [class*="st-key-navsel_2"] button p::before {{ background: {TEXT2}; }}
    [class*="st-key-nav_3"] button p::before, [class*="st-key-navsel_3"] button p::before {{ background: {DONE}; }}
    [class*="st-key-nav_4"] button p::before, [class*="st-key-navsel_4"] button p::before {{ background: {STRONG}; }}
    [class*="st-key-nav"] button > div {{ justify-content: flex-start; width: 100%; }}
    [class*="st-key-nav"] button p {{ font-size: 0.9rem; }}
    [class*="st-key-nav_"] button:hover {{ background: {HOVER}; color: {TEXT}; }}
    [class*="st-key-navsel_"] button {{ background: #FFFFFF; box-shadow: 0 0 0 1px {BORDER}; }}
    [class*="st-key-navsel_"] button p {{ color: {TEXT}; font-weight: 600; }}
    .site-list a {{ display: flex; align-items: center; gap: 0.55rem; padding: 0.32rem 0.6rem; border-radius: 6px;
        color: {TEXT}; text-decoration: none; font-size: 0.9rem; }}
    .site-list a:hover {{ background: {HOVER}; }}
    .site-list {{ padding-bottom: 0.2rem; }}
    .site-list.last {{ padding-bottom: 1.25rem; }}  /* 맨 아래 사이트 밑 숨 쉴 공간 */
    .site-list .site-name {{ white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
    .nav-sub {{ font-size: 0.7rem; color: {FAINT}; margin: 0.3rem 0 0 0.6rem; }}
    .site-list a {{ padding-top: 0.26rem; padding-bottom: 0.26rem; }}
    /* 사이트 아이콘: 평소엔 무채색, 마우스를 올리면 원래 색 (사용자가 좋아한 방식 — 유지) */
    .site-list img {{ width: 16px; height: 16px; border-radius: 3px; filter: grayscale(1); opacity: 0.6;
        transition: filter 0.2s, opacity 0.2s; }}
    .site-list a:hover img {{ filter: none; opacity: 1; }}
    .site-list .site-note {{ font-size: 0.68rem; color: {FAINT}; background: {SUBTLE}; border-radius: 4px;
        padding: 0 0.3rem; }}
    .site-list .ext {{ margin-left: auto; color: {MUTED}; font-size: 0.75rem; }}

    /* 프로필(사이드바 위) */
    .avatar {{ display: inline-flex; align-items: center; justify-content: center; flex: none;
        width: 28px; height: 28px; border-radius: 50%; background: {ACCENT}; color: #FFFFFF;
        font-size: 0.8rem; font-weight: 700; }}
    .avatar.lg {{ width: 52px; height: 52px; font-size: 1.3rem; }}
    [class*="st-key-profile"] {{ position: relative; gap: 0; padding: 0.45rem 0.6rem; border-radius: 8px;
        border: 1px solid {BORDER}; background: {BG}; margin-top: 0.4rem; }}
    [class*="st-key-profile"]:hover {{ border-color: {STRONG}; }}
    .st-key-profile_sel {{ border-color: {ACCENT}; }}
    [class*="st-key-profile"] .stElementContainer {{ position: static !important; }}
    [class*="st-key-profile"] .stButton {{ position: absolute; inset: 0; z-index: 2; width: auto !important; }}
    [class*="st-key-profile"] .stButton button {{ width: 100%; height: 100%; opacity: 0; cursor: pointer; }}
    .profile-row {{ display: flex; align-items: center; gap: 0.6rem; }}
    .profile-name {{ font-weight: 600; font-size: 0.9rem; color: {TEXT}; line-height: 1.2; }}
    .profile-sub {{ font-size: 0.72rem; color: {MUTED}; }}
    .st-key-login_box {{ margin-top: 0.4rem; }}

    /* 로그인·계정 화면 */
    .st-key-auth_wrap {{ max-width: 900px; margin-top: 1.2rem; }}
    /* 로그인·회원가입 카드 (나타날 때 reveal 움직임) */
    .st-key-reveal_authbox {{ background: {BG}; border: 1px solid {BORDER}; border-radius: 12px;
        padding: 1.3rem 1.4rem 1.1rem; box-shadow: 0 1px 2px rgba(0,0,0,0.04), 0 8px 24px rgba(0,0,0,0.04); }}
    .auth-title {{ font-size: 1.3rem; font-weight: 700; color: {TEXT}; letter-spacing: -0.01em; }}
    /* 오른쪽: 로그인하면 좋은 점 */
    .auth-side {{ background: {CELL}; border: 1px solid {BORDER}; border-radius: 12px; padding: 1.3rem 1.4rem; }}
    .auth-side-title {{ font-size: 0.8rem; font-weight: 600; color: {MUTED}; margin-bottom: 0.9rem; }}
    .auth-point {{ display: flex; gap: 0.8rem; align-items: flex-start; padding: 0.75rem 0;
        border-top: 1px solid {BORDER}; }}
    .auth-side-title + .auth-point {{ border-top: none; padding-top: 0; }}
    .auth-point .num {{ flex: none; font-size: 0.78rem; font-weight: 700; color: {ACCENT};
        font-variant-numeric: tabular-nums; padding-top: 0.1rem; }}
    .auth-point b {{ display: block; font-size: 0.95rem; color: {TEXT}; font-weight: 600; }}
    .auth-point p {{ margin: 0.15rem 0 0; font-size: 0.84rem; line-height: 1.5; color: {MUTED}; }}
    .auth-side-note {{ margin-top: 0.6rem; padding-top: 0.75rem; border-top: 1px solid {BORDER};
        font-size: 0.8rem; color: {MUTED}; }}
    .st-key-account_wrap {{ max-width: 720px; }}
    .account-head {{ display: flex; align-items: center; gap: 0.9rem; margin-bottom: 1rem; }}
    .account-stats {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 0.6rem; }}
    .account-stats .cell {{ background: {CELL}; border: 1px solid {BORDER}; border-radius: 10px; padding: 0.8rem 1rem; }}
    .account-stats .label {{ font-size: 0.75rem; color: {MUTED}; }}
    .account-stats .num {{ font-size: 1.5rem; font-weight: 700; color: {TEXT}; font-variant-numeric: tabular-nums; }}
    .pilot-note {{ margin-top: 1.2rem; font-size: 0.78rem; color: {MUTED}; line-height: 1.5; }}
    .st-key-danger button {{ border-color: {URGENT_BORDER}; }}
    .st-key-danger button p {{ color: {URGENT}; }}
    .st-key-danger button:hover {{ background: {URGENT_BG}; border-color: {URGENT}; }}
    @media (max-width: 640px) {{ .account-stats {{ grid-template-columns: repeat(2, 1fr); }} }}

    /* 사이드바 아래 도구: 바닥에 붙어 늘 보임 */
    /* Streamlit이 이 묶음을 같은 크기의 바깥 상자(stLayoutWrapper)로 한 번 더 감싸서, 안쪽에 sticky를 주면
       움직일 공간이 없어 안 붙음 → 바깥 상자에 sticky (화면이 낮으면 공고 찾기 목록만 스크롤되고 도구는 바닥에 보임) */
    [data-testid="stLayoutWrapper"]:has(> .st-key-side_tools) {{ background: {SIDEBAR}; margin-top: 0.4rem;
        padding-bottom: 0.4rem; }}
    /* 두 도구가 접혀 있을 때만 바닥에 고정. 하나를 펼치면 내용이 화면보다 길어지므로 고정을 풀어 스크롤로 끝까지 보이게 */
    [data-testid="stLayoutWrapper"]:has(> .st-key-side_tools):not(:has(details[open])) {{
        position: sticky; bottom: 0; z-index: 5; }}
    .st-key-side_tools {{ background: {SIDEBAR}; padding: 0.6rem 0 0; border-top: 1px solid {BORDER}; gap: 0.4rem; }}
    .st-key-side_tools [data-testid="stExpander"] details {{ background: {BG}; }}
    .st-key-side_tools [data-testid="stExpander"] summary {{ padding: 0.5rem 0.75rem; }}
    .st-key-side_tools [data-testid="stExpander"] summary p {{ font-size: 0.85rem; }}

    /* 위쪽 입력 줄: 스크롤해도 위에 붙어 있음, 여백은 얇게 */
    .st-key-toolbar_box {{ position: sticky; top: 0; z-index: 50; background: {BG};
        padding: 0.2rem 0 0.45rem; border-bottom: 1px solid {BORDER}; margin-bottom: 1rem; }}
    .st-key-toolbar_box [data-baseweb="input"], .st-key-toolbar_box [data-baseweb="textarea"] {{
        background: {SIDEBAR}; border: 1px solid {BORDER};
        border-radius: 8px; transition: border-color 0.2s, box-shadow 0.2s, background-color 0.2s; }}
    .st-key-toolbar_box [data-baseweb="input"]:focus-within,
    .st-key-toolbar_box [data-baseweb="textarea"]:focus-within {{ background: {BG}; border-color: {ACCENT};
        box-shadow: 0 0 0 3px rgba(24,24,27,0.08); }}
    .st-key-toolbar_box input::placeholder, .st-key-toolbar_box textarea::placeholder {{ color: {FAINT}; }}
    .st-key-toolbar_box textarea {{ background: transparent; line-height: 1.45; }}
    [data-testid="InputInstructions"] {{ display: none; }}  /* 'Press Enter…' 안내가 입력 글자와 겹침 (PC·휴대폰 모두) */
    button[kind="primary"], button[kind="primaryFormSubmit"] {{ transition: background-color 0.2s, transform 0.1s; }}
    button[kind="primary"]:active, button[kind="primaryFormSubmit"]:active {{ transform: scale(0.98); }}

    /* 상세 버튼 위계: 공고 원문 강조 / 삭제는 힘 빼기 */
    .st-key-act_origin_main a {{ background: {BG} !important; border: 1px solid {STRONG} !important;
        box-shadow: 0 1px 2px rgba(0,0,0,0.04); transition: all 0.2s ease; }}
    .st-key-act_origin_main a:hover {{ background: {HOVER} !important; border-color: {ACCENT} !important; }}
    .st-key-act_origin_main a p {{ color: {TEXT}; font-weight: 600; }}
    .st-key-act_delete button {{ border-color: transparent; background: transparent; }}
    .st-key-act_delete button p {{ color: {MUTED}; }}
    .st-key-act_delete button:hover {{ border-color: {URGENT_BORDER}; background: {URGENT_BG}; }}
    .st-key-act_delete button:hover p {{ color: {URGENT}; }}

    /* 진행 상태: 회색 트랙 안에서 흰 알약이 움직이는 스위치 */
    .st-key-status_switch [data-testid="stButtonGroup"] > div {{ display: inline-flex; gap: 2px; padding: 3px;
        background: {HOVER}; border: 1px solid {BORDER}; border-radius: 8px; }}
    .st-key-status_switch button {{ border: none !important; background: transparent !important;
        border-radius: 6px !important; min-height: 1.9rem; padding: 0.15rem 0.9rem; box-shadow: none; }}
    .st-key-status_switch button p {{ color: {MUTED}; font-size: 0.85rem; }}
    .st-key-status_switch button[aria-checked="true"], .st-key-status_switch button[aria-pressed="true"] {{
        background: #FFFFFF !important; box-shadow: 0 1px 3px rgba(0,0,0,0.08), 0 0 0 1px rgba(0,0,0,0.03); }}
    .st-key-status_switch button[aria-checked="true"] p, .st-key-status_switch button[aria-pressed="true"] p {{
        color: {TEXT}; font-weight: 600; }}
    /* 세 번째(지원 완료)가 선택되면 초록 */
    .st-key-status_switch button:last-child[aria-checked="true"] p,
    .st-key-status_switch button:last-child[aria-pressed="true"] p {{ color: {DONE}; }}
    /* 첫 번째(관심)는 기본 상태라 차분한 글자색 */
    .st-key-status_switch button:first-child[aria-checked="true"] p,
    .st-key-status_switch button:first-child[aria-pressed="true"] p {{ color: {TEXT}; }}
    .page-title {{ font-size: 1.35rem; font-weight: 700; color: {TEXT}; letter-spacing: -0.01em; }}

    /* 보관함 카드 (카드 전체가 눌림) */
    [class*="st-key-card"] {{ position: relative; gap: 0; height: 100%; padding: 0.85rem 0.95rem;
        background: {BG}; border: 1px solid {BORDER}; border-radius: 10px;
        transition: border-color 0.2s ease, box-shadow 0.2s ease, transform 0.2s ease; }}
    /* 마우스를 올리면 0.2초 동안 3px 떠오르고 그림자가 진해짐 (교안 4교시 '작은 움직임' 예시) */
    [class*="st-key-card_"]:hover {{ border-color: {STRONG}; transform: translateY(-3px);
        box-shadow: 0 8px 20px rgba(0,0,0,0.08); }}
    [class*="st-key-cardsel_"] {{ border-color: {ACCENT}; }}
    /* 진행 상태별 카드 구분: 왼쪽 굵은 선 (지원 예정 = 진회색, 지원 완료 = 초록) */
    [class*="st-key-card"]:has(.status.s1) {{ border-left: 3px solid {TEXT2}; }}
    [class*="st-key-card"]:has(.status.s2) {{ border-left: 3px solid {DONE}; background: #FBFEFC; }}
    [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] [class*="st-key-card"]) {{ flex-wrap: wrap; }}
    [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] [class*="st-key-card"]) > [data-testid="stColumn"] {{
        min-width: 230px; }}
    .card-top {{ display: flex; align-items: center; gap: 0.35rem; }}
    .card-due {{ margin-left: auto; color: {MUTED}; font-size: 0.74rem; white-space: nowrap; }}
    .card-meta {{ margin-top: 0.55rem; font-size: 0.8rem; color: {TEXT}; line-height: 1.6; min-height: 3.2em; }}
    .card-meta > div {{ white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
    .card-meta .k {{ color: {MUTED}; margin-right: 0.4rem; }}
    .card-tags {{ margin-top: 0.45rem; min-height: 1.35rem; }}  /* 태그가 없어도 카드 높이 유지 */
    .compare-wrap {{ overflow-x: auto; margin-top: 0.6rem; border: 1px solid {BORDER}; border-radius: 10px; }}
    table.compare {{ width: 100%; border-collapse: collapse; font-size: 0.88rem; min-width: 560px; table-layout: fixed; }}
    table.compare th, table.compare td {{ padding: 0.6rem 0.8rem; border-bottom: 1px solid {SUBTLE};
        text-align: left; vertical-align: top; color: {TEXT2}; }}
    table.compare thead th {{ background: {CELL}; color: {TEXT}; font-weight: 600; }}
    table.compare thead th:first-child {{ width: 6.5rem; }}  /* 고정 배치: 항목 이름 열만 좁게, 공고 열은 같은 너비 */
    table.compare tbody th {{ width: 6.5rem; color: {MUTED}; font-weight: 500; white-space: nowrap; }}
    table.compare tr:last-child th, table.compare tr:last-child td {{ border-bottom: none; }}
    .tag {{ display: inline-block; margin: 0 0.25rem 0.2rem 0; padding: 0.05rem 0.45rem; border-radius: 4px;
        font-size: 0.72rem; color: {MUTED}; background: {SUBTLE}; }}
    .tag.example {{ color: {MUTED}; background: {BG}; box-shadow: inset 0 0 0 1px {BORDER}; }}
    .st-key-example_banner {{ background: {CELL}; border: 1px solid {BORDER}; border-radius: 8px;
        padding: 0.25rem 0.4rem 0.25rem 0.8rem; }}
    /* 주말·공휴일 마감 안내 (상세 '남은 기간' 칸) */
    .day-off {{ margin-top: 0.35rem; font-size: 0.74rem; line-height: 1.35; color: {SOON}; }}
    /* 공유 링크로 받은 공고 안내 */
    .shared-note {{ margin: 0.2rem 0 0.8rem; padding: 0.6rem 0.9rem; border: 1px solid {BORDER}; border-radius: 8px;
        background: {CELL}; font-size: 0.86rem; color: {TEXT}; }}
    /* 제출 서류 체크리스트 (상세 화면) */
    .st-key-docs_check {{ gap: 0.1rem; padding-top: 0.15rem; }}
    .st-key-docs_check label p {{ font-size: 0.9rem; }}
    .st-key-docs_check label:has(input:checked) p {{ color: {MUTED}; text-decoration: line-through; }}
    .docs-count {{ color: {TEXT}; font-variant-numeric: tabular-nums; }}
    .docs-count.all {{ color: {DONE}; }}
    /* 이번 주 할 일 (보관함 '전체' 맨 위) */
    .st-key-brief {{ border: 1px solid {BORDER}; border-radius: 10px; padding: 0.8rem 1rem 0.6rem; gap: 0.15rem;
        margin: 0.4rem 0 0.6rem; background: {BG}; }}
    .brief-head {{ display: flex; flex-wrap: wrap; align-items: baseline; gap: 0.3rem 0.8rem; padding-bottom: 0.45rem; }}
    /* Streamlit 글 상자는 아래 여백이 -16px(문단 여백 상쇄용)이라 div만 쓴 칸은 실제 글자보다 16px 낮게 잡힘
       → 마우스를 올린 줄 배경이 위 제목 줄을 덮었음 (12-12). 이 상자 안에서는 0으로 */
    .st-key-brief [data-testid="stMarkdownContainer"] {{ margin-bottom: 0; }}
    .brief-title {{ font-weight: 700; color: {TEXT}; font-size: 0.95rem; }}
    .brief-stats {{ font-size: 0.82rem; color: {MUTED}; }}
    .brief-stats b {{ color: {TEXT}; font-variant-numeric: tabular-nums; }}
    .brief-stats b.urgent {{ color: {URGENT}; }}
    .brief-empty, .brief-more {{ font-size: 0.84rem; color: {MUTED}; }}
    .brief-more {{ padding-top: 0.3rem; }}
    /* 줄(todo_아이디)만 잡음: 'todo_' 로 시작하는 겹침 버튼(todo_open_…)까지 잡으면 높이 0칸 기준으로 버튼이 놓였음 */
    [class*="st-key-todo_"]:not([class*="st-key-todo_open_"]) {{ position: relative; border-radius: 8px;
        transition: background-color 0.2s ease; }}
    [class*="st-key-todo_"]:not([class*="st-key-todo_open_"]):hover {{ background: {HOVER}; }}
    [class*="st-key-todo_open_"] {{ position: absolute !important; inset: 0; z-index: 2; height: auto !important;
        width: auto !important; min-width: 0 !important; }}  /* Streamlit이 붙이는 버튼 칸 너비(16px)를 풀어 줄 전체로 */
    [class*="st-key-todo_open_"] .stButton {{ position: absolute; inset: 0; width: auto !important; }}
    [class*="st-key-todo_open_"] button {{ position: absolute; inset: 0; width: 100%; height: 100%; min-height: 0;
        opacity: 0; cursor: pointer; }}  /* 줄 어디를 눌러도 열리게 줄 전체를 덮음 */
    .todo-row {{ display: flex; align-items: center; gap: 0.6rem; padding: 0.4rem 0.4rem; min-width: 0; }}
    .todo-name {{ flex: 1; min-width: 0; color: {TEXT}; font-size: 0.9rem; font-weight: 500;
        white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
    .todo-action {{ flex: none; font-size: 0.78rem; color: {MUTED}; }}
    .example-note {{ font-size: 0.82rem; color: {MUTED}; }}
    .st-key-clear_examples {{ align-items: flex-end; }}
    .st-key-clear_examples button {{ border-color: transparent; background: transparent; width: fit-content;
        white-space: nowrap; min-height: 2rem; }}
    .st-key-clear_examples button p {{ color: {MUTED}; font-size: 0.85rem; }}
    .st-key-clear_examples button:hover {{ background: {HOVER}; }}
    .status {{ display: inline-block; padding: 0.05rem 0.45rem; border-radius: 4px; font-size: 0.74rem; font-weight: 600; }}
    .status.s1 {{ color: {TEXT}; background: {HOVER}; box-shadow: inset 0 0 0 1px {BORDER}; }}
    .status.s2 {{ color: {DONE}; background: {DONE_BG}; }}
    /* 새 Streamlit은 버튼을 감싼 칸(stElementContainer)에 position: relative를 줘서
       투명 버튼이 그 작은 칸 크기(16x0)로 줄어듦 → static으로 풀어 카드 전체를 덮게 함 */
    [class*="st-key-card"] .stElementContainer {{ position: static !important; }}
    [class*="st-key-card"] .stButton {{ position: absolute; inset: 0; z-index: 2; width: auto !important; }}
    [class*="st-key-card"] .stButton button {{ width: 100%; height: 100%; opacity: 0; cursor: pointer; }}
    /* 제목은 항상 두 줄 높이: 한 줄 제목 옆에 두 줄 제목이 있어도 주최·상금·태그 줄이 일직선 */
    .card-name {{ font-weight: 600; color: {TEXT}; line-height: 1.4; font-size: 0.95rem; margin-top: 0.55rem;
        min-height: 2.8em; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }}
    .card-sub {{ color: {MUTED}; font-size: 0.8rem; margin-top: 0.15rem;
        white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
    .badge {{ display: inline-block; padding: 0.05rem 0.45rem; border-radius: 4px; font-size: 0.78rem;
        font-weight: 600; white-space: nowrap; }}

    /* 상세: 한 줄이 너무 길지 않게 읽기 폭 제한 */
    .st-key-detail_wrap {{ max-width: 860px; }}
    .st-key-back {{ width: fit-content; }}
    .st-key-back button {{ border: none; background: transparent; padding: 0.1rem 0; min-height: 1.8rem;
        margin: 0 0 0.4rem 0; width: fit-content; white-space: nowrap; }}
    .st-key-back button p {{ white-space: nowrap; }}
    .st-key-back button p {{ color: {MUTED}; font-size: 0.85rem; }}
    .st-key-back button:hover {{ background: transparent; }}
    .st-key-back button:hover p {{ color: {TEXT}; }}
    .detail-title {{ font-size: 1.9rem; font-weight: 700; line-height: 1.25; margin: 0.2rem 0 0; color: {TEXT};
        letter-spacing: -0.01em; }}
    .summary {{ display: grid; grid-template-columns: 1.1fr 1fr 1fr 1fr; gap: 0.75rem; margin: 1.3rem 0 1rem; }}
    .summary .cell {{ background: {CELL}; border: 1px solid {BORDER}; border-radius: 10px; padding: 0.9rem 1.05rem; }}
    .summary .cell.main {{ background: {CELL}; border-color: {BORDER}; }}
    .summary .cell.main.urgent {{ background: {URGENT_BG}; border-color: {URGENT_BORDER}; }}   /* D-3 이내·오늘 마감 */
    .summary .cell.main.soon {{ background: #FFFBEB; border-color: #FDE68A; }}     /* D-7 이내 */
    .summary .cell.main.closed, .summary .cell.main.none {{ background: {CELL}; border-color: {BORDER}; }}
    .summary .label {{ color: {MUTED}; font-size: 0.75rem; font-weight: 500; margin-bottom: 0.35rem; }}
    .summary .value {{ font-weight: 600; color: {TEXT}; line-height: 1.45; font-size: 0.94rem;
        font-variant-numeric: tabular-nums; }}
    .summary .value.clamp {{ display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical;
        overflow: hidden; cursor: default; font-size: 0.875rem; line-height: 1.4; }}
    .summary .dday {{ font-size: 1.6rem; font-weight: 700; line-height: 1.1; font-variant-numeric: tabular-nums; }}
    .key-summary {{ margin: 0 0 0.9rem; padding: 0.7rem 0.95rem; border: 1px solid {BORDER}; border-radius: 8px; }}
    .key-summary .label {{ color: {MUTED}; font-size: 0.76rem; margin-bottom: 0.2rem; }}
    .key-summary ul {{ margin: 0; padding-left: 1.1rem; }}
    .key-summary li {{ margin: 0.1rem 0; color: {TEXT}; }}

    /* 캘린더 */
    .cal-title {{ font-weight: 700; font-size: 1.1rem; color: {TEXT}; }}
    .st-key-cal_nav [data-testid="stHorizontalBlock"] {{ gap: 0.3rem; flex-wrap: nowrap; }}
    .st-key-cal_nav [data-testid="stColumn"] {{ flex: 1 1 0 !important; min-width: 0 !important; width: auto !important; }}
    .st-key-cal_nav [data-testid="stColumn"]:nth-child(2) {{ flex-grow: 1.6 !important; }}  /* 휴대폰에서도 한 줄 */
    .st-key-cal_nav button {{ min-height: 2rem; padding: 0.1rem 0.5rem; }}
    /* 달력 칸은 Streamlit 7칸 열: 칸마다 투명 버튼을 덮어 날짜를 누를 수 있게 함 (카드와 같은 방식) */
    .st-key-cal_grid {{ gap: 0; margin-top: 0.6rem; border-top: 1px solid {BORDER}; border-left: 1px solid {BORDER}; }}
    .st-key-cal_grid [data-testid="stHorizontalBlock"] {{ flex-wrap: nowrap; gap: 0; }}
    .st-key-cal_grid [data-testid="stColumn"] {{ flex: 1 1 0 !important; min-width: 0 !important; width: auto !important;
        position: relative; border-right: 1px solid {BORDER}; border-bottom: 1px solid {BORDER}; }}
    .st-key-cal_grid [data-testid="stVerticalBlock"] {{ gap: 0; }}
    /* Streamlit 글 블록의 아래 여백 -16px 때문에 줄이 위로 겹치던 것 → 0으로 */
    .st-key-cal_grid [data-testid="stMarkdownContainer"] {{ margin-bottom: 0 !important; }}
    .st-key-cal_grid .stElementContainer, [class*="st-key-calday_"] {{ position: static !important; }}
    [class*="st-key-calday_"] .stButton {{ position: absolute; inset: 0; z-index: 2; width: auto !important; }}
    [class*="st-key-calday_"] .stButton button {{ width: 100%; height: 100%; opacity: 0; cursor: pointer; }}
    .st-key-cal_grid [data-testid="stColumn"] {{ transition: background-color 0.2s ease, box-shadow 0.2s ease; }}
    .st-key-cal_grid [data-testid="stColumn"]:has([class*="st-key-calday_"]):hover {{ background: {HOVER}; }}
    .st-key-cal_grid [data-testid="stColumn"]:has(.cal-cell.picked) {{ background: {ACCENT_BG};
        box-shadow: inset 0 0 0 2px {ACCENT}; }}
    .st-key-cal_grid [data-testid="stColumn"]:has(.cal-cell.empty) {{ background: {SIDEBAR}; }}
    .cal-week-head {{ display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); }}
    .cal-head:first-child {{ color: {URGENT}; }}  /* 일요일 */
    .cal-head {{ padding: 0.35rem; font-size: 0.76rem; color: {MUTED}; text-align: center;
        border-right: 1px solid {BORDER}; border-bottom: 1px solid {BORDER}; background: {SIDEBAR}; }}
    .cal-cell {{ min-height: 82px; padding: 0.3rem; }}
    .cal-day {{ font-size: 0.78rem; color: {MUTED}; margin-bottom: 0.2rem; }}
    .cal-cell.today .cal-day {{ display: inline-block; min-width: 1.4rem; text-align: center; border-radius: 999px;
        color: #FFFFFF; background: {ACCENT}; font-weight: 600; }}
    .cal-chip {{ font-size: 0.72rem; line-height: 1.3; padding: 0.1rem 0.3rem; margin-bottom: 0.15rem; border-radius: 4px;
        white-space: nowrap; overflow: hidden; text-overflow: ellipsis; color: {ACCENT}; background: {ACCENT_BG}; }}
    .cal-chip.urgent {{ color: {URGENT}; background: {URGENT_BG}; }}
    .cal-chip.soon {{ color: #B45309; background: #FFFBEB; }}
    .cal-chip.closed {{ color: {CLOSED}; background: {SUBTLE}; }}
    .cal-more {{ font-size: 0.7rem; color: {MUTED}; }}

    .box {{ padding: 0.2rem 0 0.6rem; margin-bottom: 1rem; }}
    .box .section-title {{ padding-bottom: 0.4rem; margin-bottom: 0.35rem; border-bottom: 1px solid {SUBTLE}; }}
    .kv {{ width: 100%; border-collapse: collapse; margin: 0; }}
    .kv tr, .kv td {{ border: none !important; background: transparent !important; }}
    .kv td {{ vertical-align: top; padding: 0.3rem 0; color: {TEXT2}; font-size: 0.94rem; line-height: 1.6; }}
    /* 원문 근거 한 줄 (확인됨: 회색 인용 / 확인 필요: 주황) */
    .evidence {{ margin-top: 0.25rem; padding-left: 0.55rem; border-left: 2px solid {BORDER};
        font-size: 0.8rem; line-height: 1.5; color: {MUTED}; }}
    .evidence.warn {{ border-left-color: {SOON}; color: #B45309; }}
    .kv td.k {{ width: 130px; color: {MUTED}; font-size: 0.875rem; white-space: nowrap; padding-right: 1rem; }}
    /* 이어 쓴 항목을 나눈 목록 (시상·일정·자격 등) */
    .kv ul.vlist {{ margin: 0; padding-left: 1.05rem; }}
    .kv ul.vlist li {{ margin: 0.1rem 0; padding-left: 0.1rem; }}
    .kv ul.vlist li::marker {{ color: {FAINT}; }}
    .kv ul.vlist b {{ color: {TEXT}; font-weight: 600; margin-right: 0.15rem; }}
    .kv a {{ color: {LINK}; text-decoration: none; border-bottom: 1px solid {LINK}55; }}

    /* 첫 화면 */
    .welcome {{ padding: 2.2rem 0 1rem; }}
    .welcome h3 {{ font-size: 1.6rem; font-weight: 700; margin: 0 0 0.35rem; color: {TEXT}; }}
    .steps {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 0.6rem; margin: 1.4rem 0 1.3rem; }}
    .step {{ background: {SIDEBAR}; border-radius: 8px; padding: 0.95rem 1rem; }}
    .step .num {{ color: {ACCENT}; font-weight: 700; font-size: 0.8rem; }}
    .step .title {{ font-weight: 600; margin: 0.25rem 0; color: {TEXT}; }}
    .step .desc {{ color: {MUTED}; font-size: 0.85rem; line-height: 1.5; }}

    /* 오른쪽 아래 Streamlit Cloud 아이콘에 글자가 가리지 않도록 오른쪽 여백을 넉넉히 둡니다. */
    .statusbar {{
        position: fixed; left: 0; right: 0; bottom: 0; z-index: 99;
        display: flex; justify-content: space-between; gap: 1rem;
        padding: 0.35rem 8.5rem 0.35rem 1.2rem; font-size: 0.78rem; color: {MUTED};
        background: {BG}; border-top: 1px solid {BORDER};
    }}
    @media (min-width: 768px) {{  /* 사이드바가 열려 있을 때만 그만큼 비켜 줌 */
        body:has(section[data-testid="stSidebar"][data-collapsed="false"]) .statusbar {{ left: 248px; }} }}
    .statusbar .error {{ color: {URGENT}; }}
    .statusbar span:last-child {{ white-space: nowrap; }}

    /* 옮기기 코드 */
    .transfer-code {{ font-size: 1.6rem; font-weight: 800; letter-spacing: 0.25em; text-align: center;
        color: {ACCENT}; background: {ACCENT_BG}; border-radius: 8px; padding: 0.4rem 0; margin: 0.4rem 0; }}

    /* AI 정리 안내 (상세 버튼 줄 아래) */
    .ai-note {{ border: 1px solid {BORDER}; margin-top: 0.7rem; padding: 0.55rem 0.8rem; border-radius: 6px; font-size: 0.82rem;
        line-height: 1.5; color: {MUTED}; background: {CELL}; }}
    .ai-note b {{ color: {TEXT}; font-weight: 600; }}

    /* 브라우저 저장소 연결용 보이지 않는 칸 */
    .st-key-storage_box, .st-key-scroll_box {{ position: absolute; width: 0; height: 0; overflow: hidden; }}

    /* 휴대폰용 붙여넣기 버튼: 넓은 화면에서는 숨김 */
    @media (min-width: 1101px) {{ .st-key-paste_box {{ display: none; }} }}

    /* 상단 입력 줄: 버튼 글자가 잘리지 않게 */
    .st-key-toolbar_box button {{ white-space: nowrap; }}
    .st-key-toolbar_box [data-testid="stColumn"]:last-child {{ min-width: 4.5rem; }}
    .toolbar-label {{ white-space: nowrap; }}

    /* 나타나는 움직임: 공고 상세, 캘린더에서 고른 날짜의 목록이 처음 그려질 때 한 번만 (반복 없음) */
    @keyframes reveal {{ from {{ opacity: 0; transform: translateY(6px); }} to {{ opacity: 1; transform: none; }} }}
    [class*="st-key-reveal_"] {{ animation: reveal 0.2s ease-out both; }}
    /* 알림(저장·삭제·상태 변경): 사이트 글꼴과 테두리에 맞춤 */
    [data-testid="stToast"] {{ border: 1px solid {BORDER}; box-shadow: 0 8px 24px rgba(0,0,0,0.08); }}
    /* 교안 1교시 3.2 모션 */
    /* Transition: 모든 버튼은 마우스를 올리면 0.2초 동안 부드럽게 색이 바뀜 (메뉴 버튼은 원래 바로 바뀌었음) */
    button {{ transition: background-color 0.2s ease, border-color 0.2s ease, color 0.2s ease, box-shadow 0.2s ease; }}
    button p {{ transition: color 0.2s ease; }}
    /* Easing: 팝업(삭제 확인 등)은 0.25초 안에, 빨리 시작해서 천천히 멈추며 열림 */
    @keyframes pop-in {{ from {{ opacity: 0; transform: translateY(8px) scale(0.98); }} to {{ opacity: 1; transform: none; }} }}
    [data-testid="stDialog"] > div {{ animation: pop-in 0.25s cubic-bezier(0.16, 1, 0.3, 1) both; }}
    /* 접었다 펴는 칸(북마크 버튼 추가 등): 펼칠 때 내용이 살짝 내려오며 나타남 */
    [data-testid="stExpander"] details[open] [data-testid="stExpanderDetails"] {{ animation: reveal 0.2s ease-out both; }}

    /* 기기에서 '동작 줄이기'를 켠 사람에게는 움직임을 모두 끔 */
    @media (prefers-reduced-motion: reduce) {{
        *, *::before, *::after {{ animation-duration: 0.01ms !important; animation-iteration-count: 1 !important;
            transition-duration: 0.01ms !important; }}
        [class*="st-key-card_"]:hover {{ transform: none; }}
    }}

    /* 좁은 화면 (노트북 화면 반쪽, 태블릿) */
    @media (max-width: 1100px) {{
        .cal-cell {{ min-height: 70px; }}
        .summary {{ grid-template-columns: repeat(2, 1fr); }}
        .steps {{ grid-template-columns: 1fr; }}
        .statusbar {{ padding-right: 7rem; }}
    }}
    /* 휴대폰 */
    @media (max-width: 640px) {{
        .detail-title {{ font-size: 1.5rem; }}
        .summary {{ grid-template-columns: 1fr; }}
        .kv td.k {{ width: 92px; white-space: normal; }}
        .statusbar span:first-child {{ overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
        .cal-chip {{ font-size: 0.62rem; padding: 0.05rem 0.15rem; }}
        .cal-cell {{ min-height: 56px; padding: 0.15rem; }}
    }}
    </style>
    """


def _minify_css(css: str) -> str:
    """주석·줄바꿈·공백을 지워 크기를 줄임 (CSS는 버튼을 누를 때마다 다시 보내짐, 12-11 경량화).
    읽기 쉬운 원본은 위 PAGE_CSS 그대로 고치면 됨."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    css = re.sub(r"\s+", " ", css)
    css = re.sub(r"\s*([{};>])\s*", r"\1", css)  # ',' 는 그대로: 'a, b' 안 공백은 무해하고 문자열 안 쉼표 보호
    # 한 줄로 몽땅 붙이면 Streamlit 마크다운이 <style>을 통째로 버림 → 규칙마다 줄바꿈은 남김
    css = css.replace(";}", "}").replace("}", "}\n").replace("<style>", "<style>\n")
    return css.strip()


PAGE_CSS = _minify_css(PAGE_CSS)
