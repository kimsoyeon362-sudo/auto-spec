"""auto-spec - 공모전 공고 정리기 (웹 버전, Streamlit).

데스크톱 버전(ui.py)과 같은 화면 구조를 웹으로 옮긴 파일입니다.
  - 위: 공고 URL 입력 + 분석 버튼
  - 왼쪽: 저장한 공고 목록 (검색, 마감일 색상)
  - 오른쪽: 공고 상세 (마감 표시, 버튼, 항목별 정리, 수정)
  - 아래: 상태 표시줄

분석 로직은 fetcher → parser → extractor를 그대로 사용합니다.

로컬 실행:   streamlit run app.py
배포:        Streamlit Community Cloud (Secrets에 OPENAI_API_KEY 등록)
"""

import copy
import hashlib
import html
import json
import os
import re
import threading
import time
import uuid
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import streamlit as st
import streamlit.components.v1 as components

APP_NAME = "공모전 공고 정리기"
KST = ZoneInfo("Asia/Seoul")  # 서버 시간이 UTC라서 D-day는 한국 날짜로 계산

# 탭 아이콘(파비콘) = 로고 마크. assets/make_favicon.py로 만든 그림 (로고를 바꾸면 그 파일도 다시 실행)
FAVICON = Path(__file__).parent / "assets" / "favicon.png"
st.set_page_config(page_title=f"auto-spec · {APP_NAME}", page_icon=str(FAVICON) if FAVICON.exists() else "📋",
                   layout="wide")


# ── API 키 준비 ───────────────────────────────────────────
# 배포 환경에는 .env가 없으므로 Streamlit Secrets 값을 환경 변수로 옮깁니다.
# (extractor.py는 os.getenv로 읽기 때문에 수정 없이 그대로 동작)
def load_secrets_to_env() -> None:
    try:
        for key in ("OPENAI_API_KEY", "OPENAI_MODEL", "ANALYSIS_LIMIT_PER_HOUR",
                    "TURSO_DATABASE_URL", "TURSO_AUTH_TOKEN", "JINA_API_KEY", "APP_URL"):
            if key in st.secrets and not os.getenv(key):
                os.environ[key] = str(st.secrets[key])
    except FileNotFoundError:  # 로컬에서 secrets.toml 없이 .env만 쓰는 경우
        pass


load_secrets_to_env()

from extractor import (  # noqa: E402
    MAX_IMAGES, MIN_PASTED_TEXT, NOT_STATED, ExtractError, classify_input, extract_info, extract_info_from_images,
    find_urls,
)
from extractor import _fix_contradictions as fix_contradictions  # noqa: E402
from fetcher import fetch_html, fetch_image, fetch_rendered_text, normalize_url  # noqa: E402
from parser import ImageOnlyError, ParseError, ScriptRenderedError, parse_html  # noqa: E402
import storage  # noqa: E402  (SQLite 저장)


# ── 색·항목 정의 (ui.py와 동일) ──────────────────────────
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

LABELS = {
    "competition_name": "공모전 이름",
    "hosting_organization": "주최·주관",
    "deadline": "마감일",
    "participant_eligibility": "참가 자격",
    "participation_type": "참가 방식",
    "max_team_members": "팀 최대 인원",
    "contest_period": "접수 기간",
    "major_schedule": "심사·발표 일정",
    "contest_topics": "공모 주제",
    "prize_details": "시상 내역",
    "submission_method": "접수 방법",
    "required_documents": "제출 서류",
    "official_homepage": "공식 홈페이지",
    "related_links": "관련 링크",
    "contact_information": "문의처",
    "other_conditions": "유의 사항",
    "category": "분야",
    "summary": "핵심 요약",
}
# 보관함에서 나눠 보는 진행 상태 (저장할 때 '관심'으로 시작)
STATUSES = ["관심", "지원 예정", "지원 완료"]
SECTIONS = [
    ("참가", ["participant_eligibility", "participation_type", "max_team_members"]),
    ("일정", ["contest_period", "major_schedule"]),
    ("주제와 시상", ["contest_topics", "prize_details"]),
    ("접수", ["submission_method", "required_documents"]),
    ("링크", ["official_homepage", "related_links"]),
    ("문의 및 기타", ["contact_information", "other_conditions"]),
]
EDIT_SECTIONS = [("기본 정보", ["competition_name", "hosting_organization", "deadline", "category", "summary"])] + SECTIONS
SINGLE_LINE = {"competition_name", "deadline", "participation_type", "max_team_members", "category"}
SHOWN_ON_TOP = {"competition_name", "deadline", "category", "summary"}  # 상세 위쪽에 따로 보여 주는 항목
LINK_FIELDS = {"official_homepage", "related_links"}
APPLY_WORDS = ("온라인 접수", "접수하기", "접수 페이지", "참가 신청", "참가신청", "신청하기", "지원하기", "apply")
STEPS = ["페이지에 접속하는 중", "본문을 정리하는 중", "공고 정보를 추출하는 중"]

SAMPLE = {
    "id": None, "url": "", "title": "", "saved_at": None, "sample": True,
    "info": {
        "competition_name": "2026 AI 콘텐츠 공모전",
        "hosting_organization": "주최: 한빛문화재단(예시) / 주관: 한빛AI연구소(예시)",
        "deadline": "2026-12-31",
        "participant_eligibility": "대학생 및 일반인",
        "participation_type": "개인 또는 팀",
        "max_team_members": "5명",
        "contest_period": "2026.10.20(화) ~ 2026.12.31(목) 18:00",
        "major_schedule": "1차 심사: 2027.01.05\n결과 발표: 2027.01.15\n시상식: 2027.01.22",
        "contest_topics": "AI를 활용한 창의적인 콘텐츠 제작 및 아이디어 제안",
        "prize_details": "대상 1팀: 100만원\n최우수상 2팀: 각 50만원\n우수상 3팀: 각 20만원",
        "submission_method": "공식 홈페이지 온라인 접수",
        "required_documents": "참가신청서, 작품 파일(PDF 또는 MP4), 재학증명서",
        # 가상의 공고라 실제로 열리는 주소를 넣지 않습니다(누르면 엉뚱한 사이트로 가지 않도록).
        "official_homepage": "(예시) 실제 공고에서는 여기에 공식 홈페이지 링크가 나와요",
        "related_links": "(예시) 온라인 접수 페이지\n(예시) 공모요강.hwp 첨부파일",
        "contact_information": "(예시) 담당자 이메일 / 전화번호",
        "other_conditions": "수상작의 저작권은 응모자에게 있으며, 주최 측은 홍보 목적으로 사용할 수 있습니다.",
        "category": "기획/아이디어, 사진/영상",
        "summary": "AI로 만든 콘텐츠나 아이디어를 제안하는 공모전\n대학생·일반인 누구나, 개인 또는 5명 이하 팀\n대상 100만원 등 총 6팀 시상",
    },
}


# ── 화면 스타일 ───────────────────────────────────────────
# UI 수정은 주로 여기(CSS)와 아래 render_* 함수들에서 하면 됩니다.
st.markdown(
    f"""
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
        transition: filter 0.15s, opacity 0.15s; }}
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
    .st-key-auth_wrap {{ max-width: 440px; margin-top: 1rem; }}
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
        border-radius: 8px; transition: border-color 0.15s, box-shadow 0.15s, background-color 0.15s; }}
    .st-key-toolbar_box [data-baseweb="input"]:focus-within,
    .st-key-toolbar_box [data-baseweb="textarea"]:focus-within {{ background: {BG}; border-color: {ACCENT};
        box-shadow: 0 0 0 3px rgba(24,24,27,0.08); }}
    .st-key-toolbar_box input::placeholder, .st-key-toolbar_box textarea::placeholder {{ color: {FAINT}; }}
    .st-key-toolbar_box textarea {{ background: transparent; line-height: 1.45; }}
    [data-testid="InputInstructions"] {{ display: none; }}  /* 'Press Enter…' 안내가 입력 글자와 겹침 (PC·휴대폰 모두) */
    button[kind="primary"], button[kind="primaryFormSubmit"] {{ transition: background-color 0.15s, transform 0.1s; }}
    button[kind="primary"]:active, button[kind="primaryFormSubmit"]:active {{ transform: scale(0.98); }}

    /* 상세 버튼 위계: 공고 원문 강조 / 삭제는 힘 빼기 */
    .st-key-act_origin_main a {{ background: {BG} !important; border: 1px solid {STRONG} !important;
        box-shadow: 0 1px 2px rgba(0,0,0,0.04); transition: all 0.15s ease; }}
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
        transition: border-color 0.15s, box-shadow 0.15s; }}
    [class*="st-key-card_"]:hover {{ border-color: {STRONG}; box-shadow: 0 2px 8px rgba(0,0,0,0.05); }}
    [class*="st-key-cardsel_"] {{ border-color: {ACCENT}; }}
    [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] [class*="st-key-card"]) {{ flex-wrap: wrap; }}
    [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] [class*="st-key-card"]) > [data-testid="stColumn"] {{
        min-width: 230px; }}
    .card-top {{ display: flex; align-items: center; gap: 0.35rem; }}
    .card-due {{ margin-left: auto; color: {MUTED}; font-size: 0.74rem; white-space: nowrap; }}
    .card-meta {{ margin-top: 0.55rem; font-size: 0.8rem; color: {TEXT}; line-height: 1.6; min-height: 3.2em; }}
    .card-meta > div {{ white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
    .card-meta .k {{ color: {MUTED}; margin-right: 0.4rem; }}
    .card-tags {{ margin-top: 0.45rem; min-height: 1.35rem; }}  /* 태그가 없어도 카드 높이 유지 */
    .tag {{ display: inline-block; margin: 0 0.25rem 0.2rem 0; padding: 0.05rem 0.45rem; border-radius: 4px;
        font-size: 0.72rem; color: {MUTED}; background: {SUBTLE}; }}
    .tag.example {{ color: {MUTED}; background: {BG}; box-shadow: inset 0 0 0 1px {BORDER}; }}
    .st-key-example_banner {{ background: {CELL}; border: 1px solid {BORDER}; border-radius: 8px;
        padding: 0.25rem 0.4rem 0.25rem 0.8rem; }}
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
    .st-key-cal_nav [data-testid="stHorizontalBlock"] {{ gap: 0.3rem; }}
    .st-key-cal_nav button {{ min-height: 2rem; padding: 0.1rem 0.5rem; }}
    .cal-grid {{ display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); margin-top: 0.6rem;
        border-top: 1px solid {BORDER}; border-left: 1px solid {BORDER}; }}
    .cal-head:first-child {{ color: {URGENT}; }}  /* 일요일 */
    .cal-head {{ padding: 0.35rem; font-size: 0.76rem; color: {MUTED}; text-align: center;
        border-right: 1px solid {BORDER}; border-bottom: 1px solid {BORDER}; background: {SIDEBAR}; }}
    .cal-cell {{ min-height: 82px; padding: 0.3rem; border-right: 1px solid {BORDER}; border-bottom: 1px solid {BORDER}; }}
    .cal-cell.empty {{ background: {SIDEBAR}; }}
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
    .kv td.k {{ width: 130px; color: {MUTED}; font-size: 0.875rem; white-space: nowrap; padding-right: 1rem; }}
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
    """,
    unsafe_allow_html=True,
)

# ── 도움 함수 (ui.py와 동일한 규칙) ───────────────────────
def has_value(value) -> bool:
    return bool(value) and str(value).strip() not in ("", NOT_STATED)


def days_left(deadline) -> int | None:
    try:
        return (date.fromisoformat(str(deadline)) - datetime.now(KST).date()).days
    except (TypeError, ValueError):
        return None


def remaining_text(days: int | None) -> str:
    if days is None:
        return "-"
    if days < 0:
        return "마감"
    if days == 0:
        return "오늘"
    return f"{days}일"


def remaining_color(days: int | None) -> str:
    if days is None:
        return MUTED
    if days < 0:
        return CLOSED
    if days <= 3:
        return URGENT
    if days <= 7:
        return SOON
    return TEXT


def find_apply_url(info: dict) -> str:
    """관련 링크·접수 방법에서 '접수/신청'이라는 이름이 붙은 URL을 찾습니다."""
    for key in ("related_links", "submission_method"):
        for line in str(info.get(key, "")).splitlines():
            urls = find_urls(line)
            name = line
            for url in urls:
                name = name.replace(url, "")
            if urls and any(word in name.lower() for word in APPLY_WORDS):
                return urls[0]
    return ""


def contest_name(record: dict) -> str:
    name = record["info"].get("competition_name")
    return name if has_value(name) else (record.get("title") or "이름 없음")


def copy_text(record: dict) -> str:
    info = record["info"]
    lines = [f"{LABELS[k]}: {info[k]}" if "\n" not in str(info[k]) else f"{LABELS[k]}:\n{info[k]}"
             for k in LABELS if has_value(info.get(k))]
    if record.get("url"):
        lines.append(f"공고 원문: {record['url']}")
    return "\n".join(lines)


def pick_url(text: str) -> str:
    """붙여 넣은 글에서 공고 주소를 꺼냅니다.

    휴대폰 '공유 → 복사'는 '공고 제목 https://...'처럼 다른 글이 붙어 오는 경우가 많아,
    글 안에 주소가 있으면 첫 번째 주소를 쓰고, 없으면 입력한 그대로(https:// 자동 추가) 씁니다.
    """
    text = (text or "").strip()
    urls = find_urls(text)
    return urls[0] if urls else normalize_url(text)


def esc(text) -> str:
    return html.escape(str(text)).replace("\n", "<br>")


def link_lines_html(text: str) -> str:
    """'이름: URL' 줄은 이름을 링크로, URL만 있으면 URL을 링크로 보여 줍니다."""
    out = []
    for line in str(text).splitlines():
        urls = find_urls(line)
        if not urls:
            out.append(esc(line))
            continue
        name = line
        for url in urls:
            name = name.replace(url, "")
        name = name.strip(" :-·|()")
        shown = name or (urls[0] if len(urls[0]) <= 70 else urls[0][:67] + "...")
        out.append(f'<a href="{html.escape(urls[0], quote=True)}" target="_blank">{esc(shown)}</a>')
    return "<br>".join(out)



# ── 요약·배지 (UI용) ──────────────────────────────────────
BADGE_STYLE = {  # 상태: (글자색, 배경색)
    "urgent": (URGENT, URGENT_BG),
    "soon": (SOON, "#FFFBEB"),
    "closed": (CLOSED, SUBTLE),
    "normal": (ACCENT, ACCENT_BG),
    "none": (MUTED, SUBTLE),
}


def deadline_state(days: int | None) -> str:
    if days is None:
        return "none"
    if days < 0:
        return "closed"
    if days <= 3:
        return "urgent"
    if days <= 7:
        return "soon"
    return "normal"


def dday_text(days: int | None) -> str:
    if days is None:
        return "날짜 미정"
    if days < 0:
        return "마감"
    if days == 0:
        return "D-day"
    return f"D-{days}"


def badge_html(days: int | None) -> str:
    fg, bg = BADGE_STYLE[deadline_state(days)]
    return f'<span class="badge" style="color:{fg};background:{bg}">{dday_text(days)}</span>'


def shorten(text: str, limit: int = 22) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def prize_summary(text) -> str:
    """'총상금' 줄이 있으면 그 금액을, 없으면 첫 줄을 짧게 보여 줍니다."""
    if not has_value(text):
        return "-"
    lines = [l.strip() for l in str(text).splitlines() if l.strip()]
    for line in lines:
        if re.search(r"총\s*상금", line):
            value = re.split(r"[:：]", line, maxsplit=1)[-1].strip()
            return shorten(value or line)

    # 총상금 줄이 없으면 첫 부문만 '대상 100만원'처럼 줄이고, 나머지 부문 수를 붙입니다.
    first = lines[0].lstrip("-·•* ")
    if re.search(r"[:：]", first):
        name, amount = (part.strip() for part in re.split(r"[:：]", first, maxsplit=1))
        name = re.sub(r"\s*\(?\d+\s*(팀|명|개|작품|편)\)?$", "", name)  # '대상 1팀' → '대상'
        amount = re.sub(r"^각\s*", "", amount)
        first = f"{name} {amount}".strip()
    rest = len(lines) - 1
    return shorten(first, 18) + (f" 외 {rest}개 부문" if rest else "")


def team_summary(info: dict) -> str:
    ptype = info.get("participation_type")
    team = info.get("max_team_members")
    if not has_value(ptype):
        return "-"
    if "팀" in ptype and has_value(team):
        return shorten(f"{ptype} · 최대 {team}")
    return ptype



# ── 상태 ──────────────────────────────────────────────────
# 저장 목록은 세션에 두고, 맨 아래 sync_browser_storage()가 방문자 브라우저에 자동 보관합니다.
# 다른 기기로 옮길 때는 '목록 파일'에서 JSON으로 내보내기/불러오기 합니다.
ss = st.session_state
ss.setdefault("saved", [])
ss.setdefault("current", None)
ss.setdefault("editing", False)
ss.setdefault("status", ("", False))
ss.setdefault("list_ver", 0)      # 바꾸면 목록 선택이 초기화됨
ss.setdefault("last_pick", None)
ss.setdefault("analysis_count", 0)
ss.setdefault("storage_loaded", False)
ss.setdefault("pending_url", "")
ss.setdefault("show_home", False)     # 로고를 눌러 첫 화면을 보는 중
ss.setdefault("uid", None)            # 이 브라우저의 식별 번호 (SQLite에서 방문자 구분)
ss.setdefault("user", None)           # 로그인한 아이디 (없으면 손님)
ss.setdefault("token", None)          # 로그인 유지 토큰 (브라우저에 보관)
ss.setdefault("token_out", None)      # 브라우저에 보낼 토큰: 문자열=저장, ""=지우기, None=그대로
ss.setdefault("page", None)           # 따로 여는 화면: "login" / "account"
ss.setdefault("login_fails", 0)       # 이번 접속에서 로그인 실패 횟수
ss.setdefault("box", "전체")          # 왼쪽 보관함 필터
ss.setdefault("view", "카드")         # 보관함 보기 방식 (카드 / 캘린더)
ss.setdefault("cal_month", None)      # 캘린더에서 보고 있는 달 (연, 월)

# 북마크 버튼으로 들어온 경우: ?url=공고주소 를 받아 바로 분석합니다.
if st.query_params.get("url"):
    ss.pending_url = pick_url(st.query_params.get("url"))
    st.query_params.clear()  # 새로고침할 때마다 다시 분석하지 않도록 주소창에서 지움


def set_status(text: str, error: bool = False) -> None:
    ss.status = (text, error)
    ss.status_fresh = error  # 오류는 다음 화면에서 입력칸 바로 아래에도 한 번 크게 보여 줌 (render_toolbar)


def open_record(record: dict | None, clear_selection: bool = True) -> None:
    ss.current = record
    ss.page = None
    ss.editing = False
    ss.scroll_top = True  # 화면이 바뀌면 맨 위부터 보이게 (scroll_to_top_once)
    if clear_selection:
        ss.list_ver += 1
        ss.last_pick = None


def save_current() -> None:
    record = ss.current
    existing = next((r for r in ss.saved if record.get("url") and r.get("url") == record["url"]), None)
    record["id"] = existing["id"] if existing else uuid.uuid4().hex
    record["saved_at"] = datetime.now(KST).isoformat(timespec="minutes")
    record["status"] = (existing or {}).get("status") or record.get("status") or STATUSES[0]
    if existing:
        ss.saved.remove(existing)
    ss.saved.insert(0, record)
    ss.list_ver += 1
    set_status("저장했어요." if not existing else "이미 저장된 공고라 새 내용으로 바꿨어요.")


@st.dialog("공고 삭제")
def confirm_delete() -> None:
    record = ss.current
    st.write(f"'{contest_name(record)}'을(를) 삭제할까요?")
    left, right = st.columns(2)
    if left.button("삭제", type="primary", width="stretch"):
        ss.saved = [r for r in ss.saved if r["id"] != record["id"]]
        open_record(None)
        set_status("삭제했어요.")
        st.rerun()
    if right.button("취소", width="stretch"):
        st.rerun()


# ── 분석 비용 보호: 결과 재사용 + 사용량 제한 ─────────────
# 같은 공고를 여러 사람이 분석해도 AI는 한 번만 부르고, 시간당 전체 분석 횟수를 제한합니다.
# 서버가 다시 시작되면 기록이 지워지지만, 요금 폭주를 막는 용도로는 충분합니다.
CACHE_TTL = 6 * 3600       # 같은 공고 결과를 재사용하는 시간 (6시간)
CACHE_MAX = 300
SESSION_LIMIT = 20         # 한 번 접속(세션)당 분석 횟수


def hourly_limit() -> int:
    try:
        return max(1, int(os.getenv("ANALYSIS_LIMIT_PER_HOUR", "60")))
    except ValueError:
        return 60


@st.cache_resource
def shared_usage() -> dict:
    """모든 방문자가 함께 쓰는 사용량·결과 기록 (서버 한 대에 하나)."""
    return {"lock": threading.Lock(), "results": {}, "hour": "", "count": 0}


def cached_extract(title: str, body: str, url: str, images: list | None) -> dict:
    digest = hashlib.sha256()
    for part in (url, title, body):
        digest.update(part.encode("utf-8") + b"\0")
    for _, data in images or []:
        digest.update(data)
    key = digest.hexdigest()

    usage = shared_usage()
    now = time.time()
    with usage["lock"]:
        hit = usage["results"].get(key)
        if hit and now - hit[0] < CACHE_TTL:
            return copy.deepcopy(hit[1])
        hour = datetime.now(KST).strftime("%Y%m%d%H")
        if usage["hour"] != hour:
            usage["hour"], usage["count"] = hour, 0
        if usage["count"] >= hourly_limit():
            raise ExtractError("지금 분석 요청이 많아요. 잠시 후(늦어도 한 시간 뒤) 다시 시도해 주세요.")
        usage["count"] += 1

    if images:
        info = extract_info_from_images(title, images, url)
    else:
        info = extract_info(title, body, url)

    with usage["lock"]:
        results = usage["results"]
        results[key] = (now, copy.deepcopy(info))
        if len(results) > CACHE_MAX:
            for old in sorted(results, key=lambda k: results[k][0])[: len(results) - CACHE_MAX]:
                del results[old]
    return info


def title_from_html(html_text: str) -> str:
    match = re.search(r"<title[^>]*>(.*?)</title>", html_text, re.IGNORECASE | re.DOTALL)
    return " ".join(html.unescape(match.group(1)).split()) if match else ""


def run_analysis(url: str, area) -> None:
    if not os.getenv("OPENAI_API_KEY"):
        set_status("AI 서비스 설정(API 키)에 문제가 있어 분석할 수 없어요. 관리자에게 알려 주세요.", error=True)
        return
    if ss.analysis_count >= SESSION_LIMIT:
        set_status(f"한 번 접속에 {SESSION_LIMIT}번까지 분석할 수 있어요. 페이지를 새로 열면 다시 할 수 있어요.", error=True)
        return
    progress = area.progress(0, text=STEPS[0] + "… (1/3)")
    try:
        html_text = fetch_html(url)
        progress.progress(1 / 3, text=STEPS[1] + "… (2/3)")
        try:
            title, body = parse_html(html_text, url)
            images = None
            if not body.strip():  # 본문이 통째로 비어 있으면 화면을 그린 뒤 불러오는 사이트일 수 있음
                raise ScriptRenderedError("공고 본문을 찾지 못했어요. 목록 페이지가 아니라 공고 하나를 연 상세 페이지 주소인지 확인해 주세요.")
        except ScriptRenderedError as notice:
            # 씽굿·데이콘처럼 자바스크립트로 그리는 사이트: 외부 읽기 서비스로 다시 읽기 (10초 안팎)
            # 이때 공고 주소가 외부 서비스(Jina Reader)로 전달되므로 화면에 알림 (README '외부 서비스' 참고)
            progress.progress(1 / 3, text="이 사이트는 화면을 그린 뒤 글을 불러와서, 외부 읽기 서비스(Jina Reader)로 "
                                          "공고 주소를 보내 다시 읽는 중… (10초쯤)")
            try:
                rendered_title, body = fetch_rendered_text(url)
            except (ValueError, RuntimeError):
                raise ParseError(str(notice)) from notice
            title = rendered_title or title_from_html(html_text)
            images = None
            if len(body.strip()) < 100:
                raise ParseError(str(notice)) from notice
        except ImageOnlyError as notice:
            # 글 없이 포스터 이미지로만 된 공고: 이미지를 내려받아 이미지로 분석합니다.
            progress.progress(1 / 3, text="포스터 이미지를 가져오는 중… (2/3)")
            title, body = notice.title, ""
            images = []
            for image_url in notice.images:
                image = fetch_image(image_url, referer=url)
                if image:
                    images.append(image)
                if len(images) >= MAX_IMAGES:
                    break
            if not images:
                raise ParseError(str(notice)) from notice
        if images is None and not body.strip():
            raise ValueError("공고 본문을 찾지 못했어요. 목록 페이지가 아니라 공고 하나를 연 상세 페이지 주소인지 확인해 주세요.")
        progress.progress(2 / 3, text=STEPS[2] + "… (3/3)")
        info = cached_extract(title, body, url, images)
        ss.analysis_count += 1
    except (ValueError, RuntimeError, ParseError, ExtractError) as error:
        set_status(str(error), error=True)
        return
    except Exception as error:  # noqa: BLE001
        set_status(f"예상하지 못한 오류가 생겼어요 ({type(error).__name__}). 잠시 후 다시 시도해 주세요.", error=True)
        return
    finally:
        progress.empty()
    open_record({"id": None, "url": url, "title": title, "saved_at": None, "info": info})
    set_status("분석을 마쳤어요. 내용을 확인하고 저장하세요.")


def run_text_analysis(text: str, area) -> None:
    """주소로는 읽을 수 없는 사이트(씽굿·티핑 등): 공고 글을 직접 붙여 넣어 분석합니다."""
    if not os.getenv("OPENAI_API_KEY"):
        set_status("AI 서비스 설정(API 키)에 문제가 있어 분석할 수 없어요. 관리자에게 알려 주세요.", error=True)
        return
    if ss.analysis_count >= SESSION_LIMIT:
        set_status(f"한 번 접속에 {SESSION_LIMIT}번까지 분석할 수 있어요. 페이지를 새로 열면 다시 할 수 있어요.", error=True)
        return
    progress = area.progress(2 / 3, text="붙여 넣은 공고 글을 정리하는 중…")
    try:
        info = cached_extract("", text, "", None)
        ss.analysis_count += 1
    except ExtractError as error:
        set_status(str(error), error=True)
        return
    except Exception as error:  # noqa: BLE001
        set_status(f"예상하지 못한 오류가 생겼어요 ({type(error).__name__}). 잠시 후 다시 시도해 주세요.", error=True)
        return
    finally:
        progress.empty()
    open_record({"id": None, "url": "", "title": "", "saved_at": None, "info": info})
    set_status("붙여 넣은 공고 글을 정리했어요. 내용을 확인하고 저장하세요.")


# ── 접근 비밀번호 (선택) ──────────────────────────────────
# Secrets에 APP_PASSWORD를 넣으면 비밀번호를 아는 사람만 분석할 수 있습니다 (API 요금 보호).
def app_password() -> str:
    try:
        return str(st.secrets.get("APP_PASSWORD", ""))
    except FileNotFoundError:
        return ""


# ── 상단 도구 막대 ────────────────────────────────────────
def render_toolbar() -> None:
    locked = bool(app_password()) and not ss.get("unlocked")
    with st.container(key="toolbar_box"), st.form("toolbar", border=False):
        c_url, c_btn = st.columns([9, 1.1], vertical_alignment="center")
        # 여러 줄 입력칸: 공고 글을 붙여 넣어도 줄바꿈이 남아야 AI와 규칙(연도 확인 등)이 문장을 구분할 수 있음
        # (한 줄 입력칸은 붙여 넣을 때 줄바꿈을 지워 '까지2023년'처럼 문장이 붙어 버렸음)
        url_value = c_url.text_area("공고 URL", placeholder="공고 주소(https://…)를 넣고 Enter, 또는 공고 글 전체를 붙여 넣고 분석",
                                    height=68, label_visibility="collapsed", key="notice_input")
        submitted = c_btn.form_submit_button("분석", type="primary", width="stretch", disabled=locked)

    # 휴대폰용: 공모전 앱·사이트에서 '링크 복사' 후 이 버튼 한 번이면 분석 (넓은 화면에서는 CSS로 숨김)
    with st.container(key="paste_box"):
        clip = _clipboard(key="clipboard", default=None)
    if isinstance(clip, dict) and clip.get("ts") != ss.get("clip_ts"):
        ss.clip_ts = clip.get("ts")
        url = pick_url(clip.get("text", "")) if clip.get("text") else ""
        if clip.get("error"):
            set_status("복사한 내용을 읽지 못했어요. 주소 칸을 길게 눌러 '붙여넣기' 한 뒤 분석을 눌러 주세요.", error=True)
        elif not url.startswith("http") or not find_urls(url):
            set_status("복사한 내용에 공고 주소가 없어요. 공고 화면에서 '링크 복사'를 한 뒤 다시 눌러 주세요.", error=True)
        else:
            ss.pending_url = url
        st.rerun()
    progress_area = st.empty()
    # 아래 상태 줄은 휴대폰에서 놓치기 쉬워서, 방금 생긴 오류는 입력칸 바로 아래에 한 번 더 보여 줌
    if ss.get("status_fresh"):
        ss.status_fresh = False
        ss.error_inline = True  # 아래 상태 줄에는 같은 문장을 다시 쓰지 않음 (PC에서 두 번 보이던 문제)
        st.error(ss.status[0].replace("://", "\\://"))  # 'https://'가 링크로 바뀌지 않게 (마크다운 자동 링크 막기)

    if locked:
        typed = st.text_input("접근 비밀번호", type="password", placeholder="분석하려면 비밀번호를 입력하세요")
        if typed:
            if typed == app_password():
                ss.unlocked = True
                st.rerun()
            st.error("비밀번호가 맞지 않아요.")

    if ss.pending_url and not locked and not ss.editing:
        url, ss.pending_url = ss.pending_url, ""
        run_analysis(url, progress_area)
        st.rerun()
    elif ss.pending_url and locked:
        st.info("북마크 버튼으로 보낸 공고가 있어요. 비밀번호를 입력하면 바로 분석해요.")

    if submitted:
        text = url_value.strip()
        url = pick_url(text)
        if not text:
            set_status("공고 주소나 공고 글을 붙여 넣으세요.", error=True)
        elif ss.editing:
            set_status("수정 중인 내용을 먼저 저장하거나 취소하세요.", error=True)
        else:
            kind = classify_input(text)
            if kind == "text":
                run_text_analysis(text, progress_area)  # 공고 글 (안에 접수 링크가 있어도 글 자체를 분석)
                st.rerun()
            elif kind == "url":
                run_analysis(url, progress_area)
                st.rerun()
            elif kind == "bad_url":
                set_status("주소 형식이 올바르지 않아요. https://로 시작하는 공고 주소 전체를 붙여 넣어 주세요.", error=True)
            else:
                set_status(f"글이 너무 짧아요. 공고 주소(https://…)나 공고 글 전체({MIN_PASTED_TEXT}자 이상)를 "
                           "붙여 넣어 주세요.", error=True)
        st.rerun()  # 안내를 입력칸 바로 아래에 바로 보여 주기 위해 다시 그림


# ── 보관함: 필터·정렬·카드 ───────────────────────────────
BOXES = ["전체", "마감 임박", "지원 예정", "지원 완료", "마감"]


def in_box(record: dict, box: str) -> bool:
    days = days_left(record["info"].get("deadline"))
    if box == "마감 임박":  # 이미 지원한 공고는 챙길 필요가 없어 빼고 셈
        return days is not None and 0 <= days <= 7 and record.get("status") != "지원 완료"
    if box == "마감":
        return days is not None and days < 0
    if box in STATUSES:
        return record.get("status", STATUSES[0]) == box
    return True


def categories_of(record: dict) -> list[str]:
    value = record["info"].get("category")
    if not has_value(value):
        return []
    # '기획/아이디어, 사진/영상' → ['기획/아이디어', '사진/영상'] (분야 이름 안의 /는 그대로 둠)
    return [c.strip() for c in re.split(r"[,，·\n]", str(value)) if c.strip()][:2]


def all_categories() -> list[str]:
    return sorted({c for r in ss.saved for c in categories_of(r)})


def sorted_records(query: str = "", box: str = "전체", category: str | None = None) -> list[dict]:
    query = query.strip().lower()
    items = [
        r for r in ss.saved
        if in_box(r, box)
        and (not category or category in categories_of(r))
        and query in (contest_name(r) + " " + str(r["info"].get("hosting_organization", ""))).lower()
    ]

    def by_deadline(record):
        days = days_left(record["info"].get("deadline"))
        if days is None:
            return (2, 0)
        return (1, -days) if days < 0 else (0, days)  # 진행 중 → 마감됨 → 날짜 없음

    return sorted(items, key=by_deadline)


def tag_html(text: str) -> str:
    return f'<span class="tag">{esc(text)}</span>'


def render_card(record: dict) -> None:
    """보관함 카드 (카드 전체가 눌림: 투명 버튼을 CSS로 카드 위에 덮음)."""
    info = record["info"]
    days = days_left(info.get("deadline"))
    selected = ss.current is not None and ss.current.get("id") == record["id"]
    org = info.get("hosting_organization")
    due = info["deadline"].replace("-", ".") + " 마감" if days is not None else "마감일 확인 필요"
    status = record.get("status", STATUSES[0])
    status_html = f'<span class="status s{STATUSES.index(status)}">{esc(status)}</span>' if status != STATUSES[0] else ""
    meta = []
    if has_value(info.get("prize_details")):
        meta.append(f'<div><span class="k">상금</span>{esc(prize_summary(info["prize_details"]))}</div>')
    if has_value(info.get("participant_eligibility")):
        meta.append(f'<div><span class="k">대상</span>{esc(shorten(info["participant_eligibility"], 24))}</div>')
    key = ("cardsel_" if selected else "card_") + record["id"]
    with st.container(key=key):
        st.markdown(
            f'<div class="card-top">{badge_html(days)}{status_html}'
            f'<span class="card-due">{esc(due)}</span></div>'
            f'<div class="card-name">{esc(contest_name(record))}</div>'
            f'<div class="card-sub">{esc(shorten(org, 34)) if has_value(org) else "주최 정보 없음"}</div>'
            f'<div class="card-meta">{"".join(meta)}</div>'
            f'<div class="card-tags">{"".join(tag_html(c) for c in categories_of(record))}'
            + (f'<span class="tag example">예시 · {esc(record.get("source") or "")}</span>' if record.get("example") else "")
            + '</div>',
            unsafe_allow_html=True,
        )
        if st.button("열기", key=f"open_{record['id']}"):
            if ss.editing:
                set_status("수정 중에는 다른 공고를 열 수 없어요. 먼저 저장하거나 취소하세요.", error=True)
            else:
                open_record(record)
            st.rerun()


def render_grid(records: list[dict], columns: int = 3) -> None:
    for start in range(0, len(records), columns):
        cols = st.columns(columns, gap="small")
        for col, record in zip(cols, records[start:start + columns]):
            with col:
                render_card(record)


def _as_text(value) -> str:
    return "" if value is None else str(value).strip()


def normalize_record(raw) -> dict | None:
    """불러온 파일의 공고 하나를 화면에서 쓰는 형태로 맞춥니다. 쓸 수 없으면 None."""
    if not isinstance(raw, dict) or not isinstance(raw.get("info"), dict):
        return None
    info = {key: (_as_text(raw["info"].get(key)) or NOT_STATED) for key in LABELS}
    if days_left(info["deadline"]) is None:
        info["deadline"] = NOT_STATED
    fix_contradictions(info)  # 예전에 저장한 공고에도 같은 모순 정리 규칙을 적용
    return {
        "id": _as_text(raw.get("id")) or uuid.uuid4().hex,
        "url": _as_text(raw.get("url")),
        "title": _as_text(raw.get("title")),
        "saved_at": _as_text(raw.get("saved_at")) or None,
        "status": raw.get("status") if raw.get("status") in STATUSES else STATUSES[0],
        **({"example": True, "source": _as_text(raw.get("source"))} if raw.get("example") else {}),
        "info": info,
    }


def merge_imported(data: list) -> tuple[list[dict], int]:
    """불러온 공고 중 새 공고만 목록에 더합니다. 같은 id나 같은 URL은 건너뜁니다."""
    known_ids = {r["id"] for r in ss.saved}
    known_urls = {r.get("url") for r in ss.saved if r.get("url")}
    new = []
    for raw in data:
        record = normalize_record(raw)
        if record is None or record["url"] in known_urls:
            continue
        if record["id"] in known_ids:
            # 다른 공고인데 id만 겹치는 경우(직접 고친 파일 등)는 새 id를 줍니다.
            if not record["url"]:
                continue
            record["id"] = uuid.uuid4().hex
        known_ids.add(record["id"])
        if record["url"]:
            known_urls.add(record["url"])
        new.append(record)
    ss.saved += new
    return new, len(data) - len(new)


# ── 왼쪽 아래: 공모전 사이트 바로가기 + 북마크 버튼 ───────
# 사이트를 둘러보다가 북마크 버튼을 누르면 '?url=지금 보던 공고'로 이 앱이 열려 바로 분석됩니다.
APP_URL = os.getenv("APP_URL", "https://auto-spec-soyeon.streamlit.app").rstrip("/")
# (이름, 목록 주소, 아이콘 주소, 안내) — 아이콘 위치가 사이트마다 달라 직접 지정
# 안내 "느릴 수 있음": 공고 내용을 자바스크립트로 나중에 불러오는 곳. 분석할 때 외부 읽기 서비스
#   (fetcher.fetch_rendered_text)로 한 번 더 읽어서 10초쯤 더 걸림. 씽굿·데이콘·Hola는 확인됨(2026-12-06),
#   나머지는 공고 주소를 못 구해 미확인. 라우드소싱은 의뢰형 디자인 마켓이라 일부러 뺌.
LINK_ONLY = "느릴 수 있음"
CONTEST_SITES = [  # 종합 공모전·대외활동
    ("위비티", "https://www.wevity.com/?c=find&s=1", "https://www.wevity.com/favicon.ico", ""),
    ("링커리어", "https://linkareer.com/list/contest", "https://linkareer.com/images/favicon.ico", ""),
    ("요즘것들", "https://www.allforyoung.com/", "https://www.allforyoung.com/favicon/favicon-32x32.png", ""),
    ("캠퍼스픽", "https://www.campuspick.com/contest", "https://www.campuspick.com/favicon.ico", ""),
    ("슥삭", "https://www.ssgsag.kr/", "https://www.ssgsag.kr/favicon.ico", ""),
    ("슈퍼루키", "https://www.superookie.com/activities", "https://www.superookie.com/icon.png", ""),
    ("올콘", "https://www.all-con.co.kr/list/contest/1", "https://www.all-con.co.kr/favicon.ico", ""),
    ("씽유", "https://thinkyou.co.kr/", "https://thinkyou.co.kr/images/favicon.ico", ""),
    ("콘테스트코리아", "https://www.contestkorea.com/",
     "https://www.contestkorea.com/img/common/favicon-32x32.png", ""),
    ("씽굿", "https://www.thinkcontest.com/thinkgood/user/contest/index.do",
     "https://www.thinkcontest.com/_res/_common/img/favicon.ico", LINK_ONLY),
    ("티핑", "https://www.tippingkorea.co.kr/kr/contest/index.php", "https://www.tippingkorea.co.kr/favicon.ico", LINK_ONLY),
    ("대티즌", "https://www.detizen.com/", "https://www.detizen.com/icon.png", LINK_ONLY),
    ("스펙토리", "https://www.spectory.net/", "https://www.spectory.net/favicon.ico", LINK_ONLY),
]
FIELD_SITES = [  # 분야별 (IT·AI / 디자인 / 창업)
    ("데이콘 · 데이터·AI", "https://dacon.io/competitions", "https://dacon.io/favicon.ico", LINK_ONLY),
    ("해커블 · 해커톤", "https://hackable.co.kr/", "https://hackable.co.kr/favicon.ico", LINK_ONLY),
    ("Hola · IT 행사", "https://holaworld.io/hola-it", "https://holaworld.io/favicon.ico", LINK_ONLY),
    ("디자인정글 · 디자인", "https://www.jungle.co.kr/contest", "https://www.jungle.co.kr/res/icons/jungle.png", ""),
    ("K-Startup · 창업", "https://www.k-startup.go.kr/", "https://www.k-startup.go.kr/cubersc/cube.ico", LINK_ONLY),
]
LINK_ONLY_TIP = ("이 사이트는 화면을 연 뒤에 공고 내용을 따로 불러와서, 분석할 때 브라우저로 한 번 더 읽어요(10초쯤 더 걸림). "
                 "그래도 안 되면 공고 글을 전체 복사해 위 입력칸에 붙여 넣으세요.")
BOOKMARKLET = (
    "javascript:(()=>{window.open('" + APP_URL
    + "/?url='+encodeURIComponent(location.href),'_blank')})()"
)


# ── 다른 기기로 옮기기 (10분짜리 코드) ───────────────────
# 로그인 없이 PC → 휴대폰으로 목록을 옮기는 방법. 서버 메모리에만 10분 보관하고 사라집니다.
# (계속 동기화하려면 로그인 + 외부 저장소가 필요 — CLAUDE.md '남은 일' 참고)
TRANSFER_TTL = 10 * 60
TRANSFER_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # 헷갈리는 0/O, 1/I 제외
TRANSFER_MAX_TRIES = 10


TRANSFER_GLOBAL_FAILS = 60  # 서버 전체에서 10분에 이만큼 틀리면 잠시 코드 입력을 막음 (새로고침 반복 대입 차단)


@st.cache_resource
def transfer_store() -> dict:
    return {"lock": threading.Lock(), "codes": {}, "fails": []}


def transfer_blocked() -> bool:
    store, now = transfer_store(), time.time()
    with store["lock"]:
        store["fails"] = [t for t in store["fails"] if t > now - TRANSFER_TTL]
        return len(store["fails"]) >= TRANSFER_GLOBAL_FAILS


def record_transfer_failure() -> None:
    store = transfer_store()
    with store["lock"]:
        store["fails"].append(time.time())


def create_transfer_code(records: list[dict]) -> str:
    import secrets
    store, now = transfer_store(), time.time()
    with store["lock"]:
        codes = store["codes"]
        for code in [c for c, (exp, _) in codes.items() if exp < now]:
            del codes[code]
        if len(codes) >= 500:  # 메모리 보호
            raise RuntimeError("지금은 코드를 만들 수 없어요. 잠시 후 다시 시도해 주세요.")
        code = "".join(secrets.choice(TRANSFER_ALPHABET) for _ in range(6))
        codes[code] = (now + TRANSFER_TTL, json.dumps(records, ensure_ascii=False))
    return code


def read_transfer_code(code: str) -> list | None:
    code = re.sub(r"[^A-Za-z0-9]", "", code).upper()
    store = transfer_store()
    with store["lock"]:
        item = store["codes"].get(code)
    if not item or item[0] < time.time():
        return None
    return json.loads(item[1])


def render_transfer() -> None:
    st.markdown('<div class="small" style="font-weight:600;margin-top:0.6rem">다른 기기로 옮기기</div>'
                '<div class="small muted">코드를 만들어 10분 안에 휴대폰 등 다른 기기에서 입력하면 목록이 옮겨져요.</div>',
                unsafe_allow_html=True)
    if st.button("옮기기 코드 만들기", disabled=not ss.saved, width="stretch", key="make_code"):
        try:
            ss.transfer_code = create_transfer_code(ss.saved)
        except RuntimeError as error:
            set_status(str(error), error=True)
    if ss.get("transfer_code"):
        st.markdown(f'<div class="transfer-code">{esc(ss.transfer_code)}</div>', unsafe_allow_html=True)

    with st.form("receive_code", border=False):
        typed = st.text_input("받은 코드", placeholder="받은 코드 6자리", label_visibility="collapsed", max_chars=8)
        received = st.form_submit_button("가져오기", width="stretch")
    if received and typed.strip():
        if ss.get("code_tries", 0) >= TRANSFER_MAX_TRIES or transfer_blocked():
            set_status("코드를 너무 많이 틀렸어요. 10분 뒤에 다시 시도해 주세요.", error=True)
            return
        data = read_transfer_code(typed)
        if data is None:
            ss.code_tries = ss.get("code_tries", 0) + 1
            record_transfer_failure()
            set_status("코드가 맞지 않거나 10분이 지났어요. 보내는 기기에서 새 코드를 만들어 주세요.", error=True)
        else:
            new, _ = merge_imported(data)
            set_status(f"다른 기기에서 공고 {len(new)}개를 가져왔어요.")
        st.rerun()


def render_bookmark_help() -> None:
    st.markdown(
        '<div class="small muted">한 번만 설치하면, 공모전 사이트에서 공고를 보다가 버튼 한 번으로 '
        '이 앱에서 바로 분석돼요. (PC 브라우저용)</div>',
        unsafe_allow_html=True,
    )
    # st.markdown은 javascript: 링크를 지우므로 별도 HTML 칸(iframe)에 그립니다.
    # 새 버전은 st.iframe, 옛 버전은 components.html (components.html은 곧 없어질 예정)
    embed = getattr(st, "iframe", None) or components.html
    embed(
        f"""
        <style>
          body {{ margin:0; font-family: -apple-system, "Segoe UI", "Malgun Gothic", sans-serif; }}
          a {{ display:inline-block; padding:6px 12px; border-radius:6px; background:{ACCENT};
               color:#fff; text-decoration:none; font-size:13px; font-weight:600; cursor:grab; }}
        </style>
        <a href="{html.escape(BOOKMARKLET, quote=True)}" title="즐겨찾기 줄로 끌어다 놓으세요"
           onclick="event.preventDefault()">auto-spec으로 보내기</a>
        """,
        height=40,
    )
    st.markdown(
        '<div class="small muted">설치 방법<br>'
        '1. 위 \'auto-spec으로 보내기\' 버튼을 브라우저 즐겨찾기 줄로 끌어다 놓아요 (즐겨찾기 줄이 안 보이면 Ctrl+Shift+B)<br>'
        '2. 공모전 사이트에서 공고 상세 화면을 연 뒤 즐겨찾기 줄의 버튼을 눌러요<br>'
        '끌어다 놓기가 안 되면 새 즐겨찾기를 만들고 주소 칸에 아래 코드를 붙여 넣으세요.</div>',
        unsafe_allow_html=True,
    )
    st.code(BOOKMARKLET, language=None)


def render_files() -> None:
    st.caption("저장한 공고는 이 브라우저에 자동으로 남아요. 다른 기기나 브라우저로 옮길 때 아래 코드나 파일을 쓰세요.")
    render_transfer()
    st.markdown('<div class="small" style="font-weight:600;margin-top:0.8rem">파일로 보관하기</div>',
                unsafe_allow_html=True)
    missing = missing_examples()
    if missing:
        more = "더 " if any(r.get("example") for r in ss.saved) else ""
        if st.button(f"IT 공모전 예시 {len(missing)}개 {more}넣기", width="stretch", key="add_examples"):
            new, _ = merge_imported(missing)
            set_status(f"실제 IT 공모전 예시 {len(new)}개를 보관함에 넣었어요.")
            open_record(None)
            st.rerun()
    st.download_button("내보내기 (saved_contests.json)",
                       data=json.dumps(ss.saved, ensure_ascii=False, indent=2),
                       file_name="saved_contests.json", mime="application/json",
                       disabled=not ss.saved, width="stretch")
    uploaded = st.file_uploader("불러오기", type="json", label_visibility="collapsed")
    if uploaded is not None and ss.get("loaded_file") != uploaded.file_id:
        ss.loaded_file = uploaded.file_id
        try:
            data = json.loads(uploaded.getvalue().decode("utf-8-sig"))
            if not isinstance(data, list):
                raise ValueError
            new, skipped = merge_imported(data)
            message = f"공고 {len(new)}개를 불러왔어요."
            if skipped:
                message += f" (이미 있거나 형식이 맞지 않는 {skipped}개는 건너뜀)"
            set_status(message)
            st.rerun()
        except (ValueError, UnicodeDecodeError):
            set_status("이 앱에서 내보낸 saved_contests.json 파일만 불러올 수 있어요.", error=True)


# ── 왼쪽 사이드바: 보관함 메뉴 + 공고 찾기 ───────────────
def choose_box(box: str) -> None:
    ss.box = box
    open_record(None)  # 메뉴를 누르면 보관함 화면으로
    ss.show_home = False


# ── 계정: 로그인·로그아웃 ────────────────────────────────
MAX_LOGIN_FAILS = 5


def log_in(username: str) -> None:
    """로그인: 계정의 목록을 불러오고, 손님일 때 저장해 둔 공고도 계정으로 옮깁니다."""
    guest = list(ss.saved)
    ss.user = username
    ss.token = storage.create_session(username)
    ss.token_out = ss.token  # 브라우저에 보관해 다음 방문에도 로그인 유지
    ss.login_fails = 0
    ss.saved = []
    merge_imported(storage.load_records(storage.account_owner(username)))
    moved, _ = merge_imported(guest)
    ss.db_snapshot = None
    save_to_database()
    open_record(None)
    ss.show_home = False
    note = f" 이 브라우저에 있던 공고 {len(moved)}개도 계정으로 옮겼어요." if moved else ""
    set_status(f"{username}님, 반가워요!{note}")


def log_out(message: str = "로그아웃했어요.") -> None:
    storage.end_session(ss.token)
    ss.user, ss.token = None, None
    ss.token_out = ""  # 브라우저의 토큰도 지움
    ss.saved = []
    merge_imported(storage.load_records(ss.uid) if ss.uid else [])  # 이 브라우저(손님) 목록으로 돌아감
    ss.db_snapshot = None
    open_record(None)
    set_status(message)


def open_page(page: str) -> None:
    if ss.editing:
        set_status("수정 중에는 이동할 수 없어요. 먼저 저장하거나 취소하세요.", error=True)
        return
    open_record(None)
    ss.show_home = False
    ss.page = page


PILOT_NOTE = ("지금은 시범 운영 중이라 서버 점검(재시작) 때 계정이 초기화될 수 있어요. "
              "저장한 공고는 이 브라우저에도 백업돼서 다시 가입하면 되살아나요.")


def avatar_html(username: str, size: str = "") -> str:
    return f'<span class="avatar {size}">{esc(username[:1].upper())}</span>'


def render_profile() -> None:
    """사이드바 맨 위: 로그인했으면 아이디와 '내 계정', 아니면 '로그인'."""
    if ss.user:
        active = ss.page == "account"
        with st.container(key="profile_sel" if active else "profile"):
            st.markdown(
                f'<div class="profile-row">{avatar_html(ss.user)}<div class="profile-text">'
                f'<div class="profile-name">{esc(ss.user)}</div><div class="profile-sub">내 계정 보기</div></div></div>',
                unsafe_allow_html=True,
            )
            st.button("내 계정", key="profbtn", on_click=open_page, args=("account",))
    else:
        with st.container(key="login_box"):
            st.button("로그인 / 회원가입", key="login_open", width="stretch", on_click=open_page, args=("login",))


def render_login_page() -> None:
    with st.container(key="auth_wrap"):
        st.markdown(
            '<div class="page-title">auto-spec 계정</div>'
            '<div class="muted small" style="margin:0.3rem 0 1rem">로그인하면 PC와 휴대폰 어디서든 같은 공고 목록을 볼 수 있어요. '
            '이메일 없이 아이디와 비밀번호만 있으면 돼요.</div>',
            unsafe_allow_html=True,
        )
        login_tab, signup_tab = st.tabs(["로그인", "회원가입"])
        with login_tab, st.form("login_form", border=False):
            username = st.text_input("아이디", key="login_id")
            password = st.text_input("비밀번호", type="password", key="login_pw")
            submitted = st.form_submit_button("로그인", type="primary", width="stretch")
        if submitted:
            # 실패 횟수는 이 접속(5회)과 서버 기록(아이디당 15분에 10회) 두 곳에서 셈 → 새로고침해도 초기화 안 됨
            if ss.login_fails >= MAX_LOGIN_FAILS or storage.login_locked(username):
                st.error("로그인을 너무 많이 실패했어요. 15분 뒤에 다시 시도해 주세요.")
            elif storage.verify_login(username, password):
                storage.clear_login_failures(username)
                log_in(username.strip().lower())
                st.rerun()
            else:
                ss.login_fails += 1
                storage.record_login_failure(username)
                st.error("아이디 또는 비밀번호가 맞지 않아요.")

        with signup_tab, st.form("signup_form", border=False):
            new_id = st.text_input("아이디", placeholder="영문 소문자·숫자·밑줄 4~20자", key="signup_id")
            new_pw = st.text_input("비밀번호", type="password", placeholder="8자 이상", key="signup_pw")
            new_pw2 = st.text_input("비밀번호 확인", type="password", key="signup_pw2")
            created = st.form_submit_button("가입하기", type="primary", width="stretch")
        if created:
            if new_pw != new_pw2:
                st.error("비밀번호 확인이 맞지 않아요.")
            else:
                try:
                    storage.create_account(new_id, new_pw)
                except storage.AccountError as error:
                    st.error(str(error))
                else:
                    log_in(new_id.strip().lower())
                    st.rerun()
        if not storage.is_persistent():  # Turso를 쓰면 서버가 재시작돼도 계정이 남아서 안내 불필요
            st.markdown(f'<div class="pilot-note">{esc(PILOT_NOTE)}</div>', unsafe_allow_html=True)


@st.dialog("계정 삭제")
def confirm_delete_account() -> None:
    st.write("계정과 계정에 저장한 공고가 모두 지워지고 되돌릴 수 없어요. 계속하려면 아이디를 입력하세요.")
    typed = st.text_input("아이디 확인", placeholder=ss.user, label_visibility="collapsed")
    left, right = st.columns(2)
    if left.button("삭제", type="primary", width="stretch", disabled=typed.strip().lower() != ss.user):
        storage.delete_account(ss.user)
        log_out("계정을 삭제했어요.")
        st.rerun()
    if right.button("취소", width="stretch"):
        st.rerun()


def render_account_page() -> None:
    info = storage.account_info(ss.user) or {}
    try:  # 데이터베이스에는 세계 표준시(UTC)로 저장 → 화면에는 한국 날짜로
        joined = datetime.fromisoformat(info["created_at"]).astimezone(KST).strftime("%Y.%m.%d")
    except (KeyError, TypeError, ValueError):
        joined = ""
    counts = {box: sum(1 for r in ss.saved if in_box(r, box)) for box in BOXES}
    with st.container(key="account_wrap"):
        st.markdown(
            f'<div class="account-head">{avatar_html(ss.user, "lg")}<div>'
            f'<div class="page-title">{esc(ss.user)}</div>'
            f'<div class="muted small">가입일 {esc(joined or "-")} · 로그인 유지 30일</div></div></div>',
            unsafe_allow_html=True,
        )
        stats = [("저장한 공고", counts["전체"]), ("마감 임박", counts["마감 임박"]),
                 ("지원 예정", counts["지원 예정"]), ("지원 완료", counts["지원 완료"])]
        st.markdown('<div class="account-stats">' + "".join(
            f'<div class="cell"><div class="label">{label}</div><div class="num">{n}</div></div>' for label, n in stats
        ) + "</div>", unsafe_allow_html=True)

        st.markdown('<div class="section-title" style="margin-top:1.4rem">비밀번호 변경</div>', unsafe_allow_html=True)
        with st.form("pw_form", border=False, clear_on_submit=True):
            old = st.text_input("현재 비밀번호", type="password")
            new = st.text_input("새 비밀번호", type="password", placeholder="8자 이상")
            new2 = st.text_input("새 비밀번호 확인", type="password")
            changed = st.form_submit_button("비밀번호 바꾸기")
        if changed:
            if new != new2:
                st.error("새 비밀번호 확인이 맞지 않아요.")
            else:
                try:
                    storage.change_password(ss.user, old, new)
                except storage.AccountError as error:
                    st.error(str(error))
                else:
                    ss.token = storage.create_session(ss.user)  # 다른 기기는 로그아웃, 이 기기는 유지
                    ss.token_out = ss.token
                    set_status("비밀번호를 바꿨어요. 다른 기기에서는 다시 로그인해야 해요.")
                    st.rerun()

        st.markdown('<div class="section-title" style="margin-top:1.4rem">내 데이터</div>', unsafe_allow_html=True)
        st.download_button("공고 목록 파일로 받기 (JSON)", data=json.dumps(ss.saved, ensure_ascii=False, indent=2),
                           file_name="saved_contests.json", mime="application/json", disabled=not ss.saved)

        st.markdown('<div class="section-title" style="margin-top:1.4rem">계정</div>', unsafe_allow_html=True)
        out_col, del_col, _ = st.columns([1, 1, 3])
        if out_col.button("로그아웃", width="stretch"):
            log_out()
            st.rerun()
        with del_col, st.container(key="danger"):
            if st.button("계정 삭제", width="stretch"):
                confirm_delete_account()
        if not storage.is_persistent():  # Turso를 쓰면 서버가 재시작돼도 계정이 남아서 안내 불필요
            st.markdown(f'<div class="pilot-note">{esc(PILOT_NOTE)}</div>', unsafe_allow_html=True)


def go_home() -> None:
    """로고를 누르면 첫 화면(사용법 3단계 + 예시)으로. 저장한 공고가 있어도 볼 수 있게."""
    if ss.editing:
        set_status("수정 중에는 이동할 수 없어요. 먼저 저장하거나 취소하세요.", error=True)
        return
    open_record(None)
    ss.show_home = True


# 로고 마크: 긴 공고를 짧은 줄로 정리한다는 뜻의 세 줄 + 마감(빨간 점). 모노크롬 팔레트에 맞춤.
LOGO_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
    '<rect width="32" height="32" rx="8" fill="#18181B"/>'
    '<rect x="8" y="9" width="16" height="3" rx="1.5" fill="#FFFFFF"/>'
    '<rect x="8" y="14.5" width="11" height="3" rx="1.5" fill="#FFFFFF" fill-opacity="0.75"/>'
    '<rect x="8" y="20" width="7" height="3" rx="1.5" fill="#FFFFFF" fill-opacity="0.5"/>'
    '<circle cx="22.5" cy="21.5" r="2.6" fill="#E11D48"/></svg>'
)
LOGO_DATA_URI = "data:image/svg+xml;base64," + __import__("base64").b64encode(LOGO_SVG.encode()).decode()


def render_logo(where: str) -> None:
    """로고 + 그 위를 덮는 투명 버튼(카드와 같은 방식). where: side(사이드바) / main(본문 위, 휴대폰·사이드바 접힘)"""
    with st.container(key=f"logo_{where}"):
        st.markdown(
            f'<div class="brand {where}"><img class="mark" src="{LOGO_DATA_URI}" alt="">'
            '<div class="brand-text"><div class="logo">auto<span>-</span>spec</div>'
            '<div class="tagline">공모전 공고, 한눈에 정리</div></div></div>',
            unsafe_allow_html=True,
        )
        st.button("처음 화면으로", key=f"logobtn_{where}", on_click=go_home)


def site_list_html(sites: list[tuple], last: bool = False) -> str:
    return f'<div class="site-list{" last" if last else ""}">' + "".join(
        f'<a href="{html.escape(url, quote=True)}" target="_blank" rel="noopener">'
        f'<img src="{html.escape(icon, quote=True)}" alt="" loading="lazy"><span class="site-name">{esc(name)}</span>'
        + (f'<span class="site-note" title="{html.escape(LINK_ONLY_TIP, quote=True)}">{esc(note)}</span>' if note else "")
        + '<span class="ext">↗</span></a>'
        for name, url, icon, note in sites
    ) + "</div>"


def render_sidebar() -> None:
    with st.sidebar:
        render_logo("side")
        render_profile()

        st.markdown('<div class="nav-title">내 보관함</div>', unsafe_allow_html=True)
        for box in BOXES:
            count = sum(1 for r in ss.saved if in_box(r, box))
            active = ss.box == box and ss.current is None and not ss.show_home and not ss.page
            with st.container(key=("navsel_" if active else "nav_") + str(BOXES.index(box))):
                st.button(f"{box} {count}", key=f"box_{box}", width="stretch",
                          on_click=choose_box, args=(box,))

        categories = all_categories()
        if categories:
            st.markdown('<div class="nav-title">분야</div>', unsafe_allow_html=True)
            st.pills("분야", categories, key="category", label_visibility="collapsed")

        st.markdown('<div class="nav-title">공고 찾기</div>', unsafe_allow_html=True)
        st.markdown(site_list_html(CONTEST_SITES), unsafe_allow_html=True)
        st.markdown('<div class="nav-sub">분야별 · IT·디자인·창업</div>', unsafe_allow_html=True)
        st.markdown(site_list_html(FIELD_SITES, last=True), unsafe_allow_html=True)
        # 사이드바가 화면보다 길어도 아래 두 도구는 바닥에 붙어 늘 보이게 (CSS: .st-key-side_tools)
        with st.container(key="side_tools"):
            with st.expander("북마크 버튼 추가"):
                render_bookmark_help()
            with st.expander("기기 이동 · 백업"):
                render_files()


# ── 메인: 보관함 (카드 / 캘린더) ─────────────────────────
VIEWS = ["카드", "캘린더"]


def render_archive() -> None:
    if not ss.saved or ss.show_home:
        render_welcome()
        return

    category = ss.get("category")
    title = ss.box + (f" · {category}" if category else "")
    head, search_col, view_col = st.columns([4, 3, 1.6], vertical_alignment="center")
    head.markdown(f'<div class="page-title">{esc(title)}</div>', unsafe_allow_html=True)
    query = search_col.text_input("검색", placeholder="이름 또는 주최 기관 검색", label_visibility="collapsed")
    # 칸을 꽉 채워서 오른쪽 끝선이 아래(예시 안내·캘린더 이동 버튼)와 맞게
    view = view_col.segmented_control("보기", VIEWS, key="view", label_visibility="collapsed",
                                      width="stretch") or "카드"

    examples = [r for r in ss.saved if r.get("example")]
    if examples:
        with st.container(key="example_banner"):  # 회색 안내 상자 안 오른쪽 끝에 '예시 지우기'
            note_col, clear_col = st.columns([5, 1.1], vertical_alignment="center")
        note_col.markdown(
            f'<div class="example-note">실제 공모전 사이트의 IT 공고 {len(examples)}개를 예시로 넣어 두었어요. '
            '마감이 지나면 "마감"으로 옮겨져요.</div>', unsafe_allow_html=True)
        with clear_col, st.container(key="clear_examples"):
            st.button("예시 지우기", width="stretch", on_click=clear_examples)

    records = sorted_records(query, ss.box, category)
    if view == "캘린더":
        render_calendar(records)
        return
    if not records:
        st.markdown('<p class="muted" style="margin-top:1.2rem">조건에 맞는 공고가 없어요.</p>',
                    unsafe_allow_html=True)
        return
    st.markdown(f'<div class="muted small" style="margin:0.2rem 0 0.6rem">{len(records)}개 · 마감 가까운 순</div>',
                unsafe_allow_html=True)
    render_grid(records)


def shift_month(year: int, month: int, step: int) -> tuple[int, int]:
    index = year * 12 + (month - 1) + step
    return index // 12, index % 12 + 1


def render_calendar(records: list[dict]) -> None:
    """마감일 달력. 날짜 칸에 그날 마감인 공고 이름을 보여 주고, 아래에 그 달 공고 카드를 둡니다."""
    import calendar

    today = datetime.now(KST).date()
    year, month = ss.cal_month or (today.year, today.month)
    title_col, nav_col = st.columns([5, 2], vertical_alignment="center")
    title_col.markdown(f'<div class="cal-title">{year}년 {month}월</div>', unsafe_allow_html=True)
    with nav_col, st.container(key="cal_nav"):  # [◀][이번 달][▶] 한 묶음, 오른쪽 정렬
        prev_col, today_col, next_col = st.columns([1, 1.6, 1], gap="small")
        if prev_col.button("◀", width="stretch", help="이전 달"):
            ss.cal_month = shift_month(year, month, -1)
            st.rerun()
        if today_col.button("이번 달", width="stretch"):
            ss.cal_month = (today.year, today.month)
            st.rerun()
        if next_col.button("▶", width="stretch", help="다음 달"):
            ss.cal_month = shift_month(year, month, 1)
            st.rerun()

    by_day: dict[int, list[dict]] = {}
    for record in records:
        try:
            due = date.fromisoformat(record["info"].get("deadline", ""))
        except ValueError:
            continue
        if (due.year, due.month) == (year, month):
            by_day.setdefault(due.day, []).append(record)

    cells = []
    for week in calendar.Calendar(firstweekday=6).monthdayscalendar(year, month):  # 일요일부터
        for day in week:
            if day == 0:
                cells.append('<div class="cal-cell empty"></div>')
                continue
            is_today = (year, month, day) == (today.year, today.month, today.day)
            chips = "".join(
                f'<div class="cal-chip {deadline_state(days_left(r["info"]["deadline"]))}">'
                f'{esc(shorten(contest_name(r), 14))}</div>'
                for r in by_day.get(day, [])[:3]
            )
            more = len(by_day.get(day, [])) - 3
            if more > 0:
                chips += f'<div class="cal-more">+{more}</div>'
            cells.append(f'<div class="cal-cell{" today" if is_today else ""}">'
                         f'<div class="cal-day">{day}</div>{chips}</div>')
    week_names = "".join(f'<div class="cal-head">{name}</div>' for name in "일월화수목금토")
    st.markdown(f'<div class="cal-grid">{week_names}{"".join(cells)}</div>', unsafe_allow_html=True)

    month_records = [r for day in sorted(by_day) for r in by_day[day]]
    st.markdown(f'<div class="section-title" style="margin-top:1.2rem">{month}월 마감 {len(month_records)}개</div>',
                unsafe_allow_html=True)
    if month_records:
        render_grid(month_records)
    no_date = sum(1 for r in records if days_left(r["info"].get("deadline")) is None)
    if no_date:
        st.markdown(f'<p class="muted small">마감일이 없는 공고 {no_date}개는 달력에 표시되지 않아요.</p>',
                    unsafe_allow_html=True)


# ── 메인: 공고 상세 ───────────────────────────────────────
def render_header(record: dict, info: dict) -> None:
    org = info.get("hosting_organization")
    tags = "".join(tag_html(c) for c in categories_of(record))
    st.markdown(
        (f'<div class="card-tags" style="margin-bottom:0.4rem">{tags}</div>' if tags else "")
        + f'<div class="detail-title">{esc(contest_name(record))}</div>'
        f'<div class="muted" style="margin-top:0.3rem">{esc(org) if has_value(org) else "주최 정보 없음"}</div>',
        unsafe_allow_html=True,
    )


def render_summary(info: dict) -> None:
    """제목 아래 요약 카드 4개: 마감 / 총상금 / 참가 방식 / 참가 대상."""
    days = days_left(info.get("deadline"))
    fg, _ = BADGE_STYLE[deadline_state(days)]
    if days is None:
        due = "마감일 확인 필요"
    else:
        due = "마감 " + info["deadline"].replace("-", ".")
        due += " · 마감됐어요" if days < 0 else " · 오늘 마감" if days == 0 else ""
    eligibility = info.get("participant_eligibility")
    eligibility = " ".join(str(eligibility).split()) if has_value(eligibility) else "-"
    prize = info.get("prize_details")
    prize_full = " / ".join(l.strip() for l in str(prize).splitlines() if l.strip()) if has_value(prize) else "-"

    def cell(label: str, value: str, full: str) -> str:
        # 최대 3줄까지 보여 주고, 더 길면 마우스를 올렸을 때 전체 내용(title)이 보임
        return (f'<div class="cell"><div class="label">{label}</div>'
                f'<div class="value clamp" title="{html.escape(full, quote=True)}">{esc(value)}</div></div>')

    st.markdown(
        '<div class="summary">'
        f'<div class="cell main {deadline_state(days)}"><div class="label">남은 기간</div>'
        f'<div class="dday" style="color:{fg}">{dday_text(days)}</div><div class="label" style="margin:0.2rem 0 0">{esc(due)}</div></div>'
        + cell("상금", prize_summary(prize), prize_full)
        + cell("참가 방식", team_summary(info), team_summary(info))
        + cell("참가 대상", eligibility, eligibility)
        + '</div>',
        unsafe_allow_html=True,
    )


def render_actions(record: dict, info: dict) -> None:
    """왼쪽: 열기·복사 버튼을 빈칸 없이 차례로 / 오른쪽: 수정·저장·삭제."""
    cols = st.columns([1.5, 1.1, 0.9, 2.5, 0.9, 0.9], vertical_alignment="center")
    left = iter(cols[:3])

    apply_url = find_apply_url(info)
    if apply_url:
        next(left).link_button("접수 페이지 열기", apply_url, type="primary", width="stretch")
    if record.get("url"):
        # 접수 버튼이 없을 때는 '공고 원문'이 가장 중요한 버튼이라 옅은 파란색으로 강조
        with next(left), st.container(key="act_origin_main" if not apply_url else "act_origin"):
            st.link_button("공고 원문 ↗", record["url"], width="stretch")
    with next(left).popover("복사", width="stretch"):
        st.caption("오른쪽 위 복사 아이콘을 누르세요.")
        st.code(copy_text(record), language=None)

    if record.get("sample"):
        cols[5].markdown('<div class="muted small" style="text-align:right;white-space:nowrap">샘플 데이터</div>',
                         unsafe_allow_html=True)
        return
    if cols[4].button("수정", width="stretch"):
        ss.editing = True
        st.rerun()
    if record.get("id"):
        with cols[5], st.container(key="act_delete"):  # 평소엔 회색 글자, 마우스를 올리면 빨간색
            if st.button("삭제", width="stretch"):
                confirm_delete()
    elif cols[5].button("저장", type="primary", width="stretch"):
        save_current()
        st.rerun()


def render_key_summary(info: dict) -> None:
    """AI가 정리한 3줄 요약."""
    summary = info.get("summary")
    if not has_value(summary):
        return
    # AI가 줄바꿈 대신 ' / '로 이어 쓰는 경우도 있어 둘 다 줄로 나눔
    lines = [l.strip(" -·•") for l in re.split(r"\n|\s/\s", str(summary)) if l.strip(" -·•")][:3]
    st.markdown(
        '<div class="key-summary"><div class="label">핵심 요약</div><ul>'
        + "".join(f"<li>{esc(l)}</li>" for l in lines) + "</ul></div>",
        unsafe_allow_html=True,
    )


def set_record_status(record: dict) -> None:
    record["status"] = ss.get(f"status_{record['id']}") or STATUSES[0]
    set_status(f"'{record['status']}'(으)로 바꿨어요.")


def render_status_picker(record: dict) -> None:
    """저장한 공고의 진행 상태 (관심 → 지원 예정 → 지원 완료)."""
    if not record.get("id"):
        return
    key = f"status_{record['id']}"
    if key not in ss:
        ss[key] = record.get("status", STATUSES[0])
    label_col, picker_col = st.columns([1, 5], vertical_alignment="center")
    label_col.markdown('<div class="muted small">진행 상태</div>', unsafe_allow_html=True)
    with picker_col, st.container(key="status_switch"):  # 회색 트랙 안 흰 알약 모양 (CSS)
        st.segmented_control("진행 상태", STATUSES, key=key, label_visibility="collapsed",
                             on_change=set_record_status, args=(record,))


def render_sections(info: dict) -> None:
    parts, shown_any = [], False
    for section, keys in SECTIONS:
        present = [k for k in keys if has_value(info.get(k))]
        if not present:
            continue
        shown_any = True
        rows = "".join(
            f'<tr><td class="k">{LABELS[k]}</td>'
            f'<td class="v">{link_lines_html(info[k]) if k in LINK_FIELDS else esc(info[k])}</td></tr>'
            for k in present
        )
        parts.append(f'<div class="box"><div class="section-title">{section}</div><table class="kv">{rows}</table></div>')

    if not shown_any:
        parts.append('<p class="muted">공고에서 정리할 수 있는 정보를 찾지 못했어요.</p>')

    missing = [LABELS[k] for k in LABELS if k not in SHOWN_ON_TOP and not has_value(info.get(k))]
    if missing:
        parts.append(f'<p class="muted small" style="margin-top:0.6rem">공고에 없는 항목: {esc(", ".join(missing))}</p>')
    st.markdown("".join(parts), unsafe_allow_html=True)


def render_edit_form(record: dict, info: dict) -> None:
    with st.form("edit", border=False):
        note, cancel_col, save_col = st.columns([5, 0.9, 0.9], vertical_alignment="center")
        note.markdown('<span class="muted">내용을 수정하는 중이에요. 빈칸은 \'공고에 미기재\'로 저장돼요.</span>',
                      unsafe_allow_html=True)
        cancelled = cancel_col.form_submit_button("취소", width="stretch")
        saved = save_col.form_submit_button("저장", type="primary", width="stretch")
        st.divider()

        values = {}
        for section, keys in EDIT_SECTIONS:
            st.markdown(f'<div class="section-title">{section}</div>', unsafe_allow_html=True)
            for key in keys:
                label_col, input_col = st.columns([1, 4])
                label_col.markdown(f'<div class="muted" style="padding-top:0.5rem">{LABELS[key]}'
                                   f'{" (YYYY-MM-DD)" if key == "deadline" else ""}</div>',
                                   unsafe_allow_html=True)
                value = info.get(key, "")
                value = "" if value == NOT_STATED else str(value)
                if key in SINGLE_LINE:
                    values[key] = input_col.text_input(LABELS[key], value, label_visibility="collapsed")
                else:
                    lines = max(2, min(value.count("\n") + 1 + len(value) // 60, 8))
                    values[key] = input_col.text_area(LABELS[key], value, height=lines * 26 + 20,
                                                      label_visibility="collapsed")

    if cancelled:
        ss.editing = False
        st.rerun()
    if saved:
        values = {k: v.strip() for k, v in values.items()}
        if values.get("deadline") and days_left(values["deadline"]) is None:
            st.error("마감일은 2026-12-31처럼 연-월-일 형식으로 입력하세요.")
            return
        info.update({k: (v or NOT_STATED) for k, v in values.items()})
        ss.editing = False
        ss.list_ver += 1
        set_status("수정한 내용을 반영했어요.")
        st.rerun()


EXAMPLES_FILE = Path(__file__).parent / "examples" / "it_contests.json"


@st.cache_data
def _examples_json(modified: float) -> str:
    """파일 수정 시각(modified)을 기억 열쇠로 써서, 예시 파일이 바뀌면 다시 읽습니다.
    (열쇠 없이 기억하면 GitHub에 새 예시를 올려도 배포 서버가 옛 내용을 계속 보여 줬음)"""
    try:
        return EXAMPLES_FILE.read_text(encoding="utf-8")
    except OSError:
        return "[]"


def _examples_modified() -> float:
    try:
        return EXAMPLES_FILE.stat().st_mtime
    except OSError:
        return 0.0


def load_examples() -> list[dict]:
    """여러 사이트의 실제 IT 공모전을 이 앱으로 미리 분석해 둔 예시 (examples/it_contests.json).
    공고는 시간이 지나면 마감되므로 가끔 새 공고로 다시 만들어 주세요 (CLAUDE.md 참고)."""
    try:
        data = json.loads(_examples_json(_examples_modified()))
    except ValueError:
        return []
    return data if isinstance(data, list) else []


def missing_examples() -> list[dict]:
    """아직 보관함에 없는 예시 공고 (같은 주소나 같은 번호가 있으면 이미 있는 것으로 봄)."""
    have_urls = {r.get("url") for r in ss.saved if r.get("url")}
    have_ids = {r.get("id") for r in ss.saved}
    return [e for e in load_examples() if e.get("url") not in have_urls and e.get("id") not in have_ids]


def clear_examples() -> None:
    before = len(ss.saved)
    ss.saved = [r for r in ss.saved if not r.get("example")]
    if ss.current is not None and ss.current.get("example"):
        open_record(None)
    set_status(f"예시 공고 {before - len(ss.saved)}개를 지웠어요.")


def render_welcome() -> None:
    """선택된 공고가 없을 때 보여 주는 첫 화면 (사용 방법 3단계 + 샘플 체험)."""
    st.markdown(
        '<div class="welcome"><h3>공모전 공고, 링크 하나로 정리하세요</h3>'
        '<div class="muted">긴 공고문을 끝까지 읽지 않아도 참가 자격, 마감일, 상금, 제출 서류를 바로 확인할 수 있어요.</div>'
        '<div class="steps">'
        '<div class="step"><div class="num">STEP 1</div><div class="title">공고 URL 붙여넣기</div>'
        '<div class="desc">공모전 사이트에서 공고 하나를 연 상세 페이지 주소를 위 입력칸에 넣으세요. 주소로 안 되는 공고는 글을 통째로 붙여 넣어도 돼요.</div></div>'
        '<div class="step"><div class="num">STEP 2</div><div class="title">항목별로 자동 정리</div>'
        '<div class="desc">공고를 읽고 참가 자격, 일정, 시상, 접수 방법을 항목별로 나눠 보여 줘요. 3줄 요약도 함께 나와요.</div></div>'
        '<div class="step"><div class="num">STEP 3</div><div class="title">저장하고 마감 관리</div>'
        '<div class="desc">저장한 공고는 마감일 순으로 정렬되고, 마감이 가까우면 색으로 표시돼요. 진행 상태와 캘린더로도 관리할 수 있어요.</div></div>'
        '</div></div>',
        unsafe_allow_html=True,
    )
    has_examples = any(r.get("example") for r in ss.saved)
    missing = missing_examples()  # 예시를 일부만 넣었으면(예: 예전 6개) 새로 생긴 것만 더 넣기
    # 보이는 버튼만 왼쪽부터 차례로 (안 보이는 버튼 자리가 빈칸으로 남지 않게)
    slots = iter(st.columns([1.6, 1.4, 1.4, 1]))
    left = next(slots) if missing else None
    right = next(slots)
    back = next(slots)
    label = f"예시 공고 {len(missing)}개 더 넣기" if has_examples else f"예시 공고 {len(missing)}개 넣어 보기"
    if left is not None and left.button(label, type="primary", width="stretch"):
        ss.show_home = False
        new, _ = merge_imported(missing)
        set_status(f"실제 IT 공모전 예시 {len(new)}개를 보관함에 넣었어요. 필요 없으면 '예시 지우기'를 누르세요.")
        st.rerun()
    if right.button("가상 샘플 1개 보기", width="stretch"):
        open_record(json.loads(json.dumps(SAMPLE)))
        st.rerun()
    if ss.saved and back.button(f"내 보관함 보기 ({len(ss.saved)})", width="stretch",
                                type="primary" if has_examples else "secondary"):
        ss.show_home = False
        st.rerun()


def back_to_archive() -> None:
    open_record(None)
    ss.show_home = False


def render_detail() -> None:
    with st.container(key="detail_wrap"):  # 읽기 폭 860px (CSS)
        _render_detail(ss.current)


def _render_detail(record: dict) -> None:
    info = record["info"]
    if not ss.editing:
        st.button("← 보관함으로" if ss.saved else "← 처음 화면으로", key="back", on_click=back_to_archive)
    render_header(record, info)
    if ss.editing:
        st.write("")
        render_edit_form(record, info)
        return
    render_summary(info)
    render_key_summary(info)
    render_actions(record, info)
    render_status_picker(record)
    if not record.get("sample"):
        st.markdown(
            '<div class="ai-note">AI가 공고를 읽고 정리한 내용이라 틀릴 수 있어요. '
            '마감일·참가 자격·제출 서류처럼 중요한 내용은 <b>공고 원문</b>에서 꼭 확인하세요. '
            '틀린 부분은 <b>수정</b>으로 고칠 수 있어요.</div>',
            unsafe_allow_html=True,
        )
    st.write("")
    render_sections(info)


# ── 하단 상태 표시줄 ──────────────────────────────────────
def render_statusbar() -> None:
    text, error = ss.status
    if error and ss.pop("error_inline", False):
        text, error = "", False  # 방금 입력칸 아래에 크게 보여 준 오류
    css = "error" if error else ""
    st.markdown(
        f'<div class="statusbar"><span class="{css}">{esc(text)}</span>'
        f'<span>저장된 공고 {len(ss.saved)}개</span></div>',
        unsafe_allow_html=True,
    )


# ── 저장: SQLite(주 저장소) + 브라우저 백업 ──────────────
# 저장한 공고는 SQLite 데이터베이스(storage.py, data/auto_spec.db)에 방문자별로 저장합니다.
# 방문자는 브라우저마다 만든 무작위 식별 번호(uid)로 구분합니다.
# Streamlit Cloud는 서버가 다시 시작되면 파일이 지워지므로, 같은 목록을 브라우저(localStorage)에도
# 백업해 두고 데이터베이스가 비어 있으면 백업에서 되살립니다.
_local_storage = components.declare_component(
    "local_storage", path=str(Path(__file__).parent / "components" / "local_storage")
)
# 휴대폰용 '복사한 주소로 바로 분석' 버튼 (render_toolbar에서 사용)
_clipboard = components.declare_component(
    "clipboard", path=str(Path(__file__).parent / "components" / "clipboard")
)


def owner_id() -> str | None:
    """지금 목록의 주인: 로그인했으면 계정('acct-아이디'), 아니면 이 브라우저 번호."""
    return storage.account_owner(ss.user) if ss.get("user") else ss.get("uid")


def save_to_database() -> None:
    """저장 목록이 바뀌었으면 SQLite에 반영합니다(같으면 아무것도 안 함)."""
    owner = owner_id()
    if not owner:
        return
    snapshot = owner + json.dumps(ss.saved, ensure_ascii=False, sort_keys=True)
    if snapshot == ss.get("db_snapshot"):
        return
    try:
        storage.replace_records(owner, ss.saved)
        ss.db_snapshot = snapshot
    except Exception as error:  # noqa: BLE001 — 저장 실패해도 브라우저 백업은 남음
        set_status(f"데이터베이스 저장에 실패했어요 ({type(error).__name__}). 이 브라우저에는 백업돼 있어요.", error=True)


def sync_browser_storage() -> None:
    # 처음 한 번 브라우저에서 uid와 백업을 받기 전에는 아무것도 쓰지 않습니다(빈 목록으로 덮어쓰기 방지).
    if ss.storage_loaded:
        save_to_database()
    payload = json.dumps(ss.saved, ensure_ascii=False) if ss.storage_loaded else None
    with st.container(key="storage_box"):
        result = _local_storage(save=payload, token=ss.token_out, key="local_storage", default=None)
    ss.token_out = None  # 한 번 보냈으면 그대로 둠
    if ss.storage_loaded or not isinstance(result, dict):
        return
    ss.storage_loaded = True
    uid = result.get("uid")
    # 브라우저 값은 무작위 번호 형식만 인정 ('acct-아이디'로 바꿔 남의 계정 목록을 여는 것 차단)
    ss.uid = uid if storage.valid_guest_id(uid) else None
    # 로그인 유지: 브라우저에 남은 토큰이 아직 유효하면 그 계정으로
    token = result.get("token")
    if token:
        username = storage.user_from_session(token)
        if username:
            ss.user, ss.token = username, token
        else:
            ss.token_out = ""  # 만료됐거나 서버가 초기화돼 없어진 토큰은 지움
            set_status("로그인이 만료됐어요. 다시 로그인해 주세요.")

    # 1) SQLite에 저장된 목록을 먼저 불러오고
    restored_from = ""
    try:
        db_records = storage.load_records(owner_id()) if owner_id() else []
    except Exception:  # noqa: BLE001
        db_records = []
    if db_records:
        merge_imported(db_records)
        restored_from = "데이터베이스"
    # 2) 브라우저 백업에만 있는 공고를 더함 (서버가 다시 시작돼 데이터베이스가 비었을 때 되살리기)
    try:
        backup = json.loads(result.get("data") or "[]")
    except ValueError:
        backup = []
    if isinstance(backup, list) and backup:
        new, _ = merge_imported(backup)
        if new and not db_records:
            restored_from = "브라우저 백업"
    added = add_new_examples_if_opted_in()
    if ss.saved and not ss.status[0]:
        note = f" 새 예시 공고 {added}개도 더했어요." if added else ""
        set_status(f"저장해 둔 공고 {len(ss.saved)}개를 불러왔어요 ({restored_from}).{note}")
    save_to_database()  # 백업에서 되살린 내용을 데이터베이스에도 반영
    st.rerun()


def add_new_examples_if_opted_in() -> int:
    """예시를 넣어 둔 사람에게는 새로 생긴 예시를 자동으로 더합니다(예: 6개 → 10개).
    '예시 지우기'로 예시를 모두 지운 사람(예시가 하나도 없음)에게는 다시 넣지 않습니다."""
    if not any(r.get("example") for r in ss.saved):
        return 0
    new, _ = merge_imported(missing_examples())
    return len(new)


def scroll_to_top_once() -> None:
    """카드를 눌러 상세로 가거나 보관함으로 돌아올 때, 아래로 내려가 있던 스크롤을 맨 위로 올립니다.
    Streamlit은 화면이 바뀌어도 스크롤 위치를 유지해서, 긴 목록 아래에서 누르면 상세의 중간부터 보였습니다."""
    if not ss.pop("scroll_top", False):
        return
    embed = getattr(st, "iframe", None) or components.html
    with st.container(key="scroll_box"):
        embed("<script>try{parent.document.querySelector('[data-testid=\"stMain\"]').scrollTo(0,0)}catch(e){}"
              f"</script><!-- {time.time()} -->", height=1)


# ── 화면 조립 ────────────────────────────────────────────
# 왼쪽: 사이드바(보관함 메뉴·공고 찾기) / 위: 고정 입력 줄 / 가운데: 보관함(카드·캘린더) 또는 공고 상세
render_sidebar()
render_logo("main")
render_toolbar()
scroll_to_top_once()
if ss.page == "login" and not ss.user:
    render_login_page()
elif ss.page == "account" and ss.user:
    render_account_page()
elif ss.current is not None:
    render_detail()
else:
    render_archive()
render_statusbar()
sync_browser_storage()
