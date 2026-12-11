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


def reload_project_modules() -> None:
    """배포 서버(Streamlit Cloud)는 새 코드를 받아도 이미 불러온 모듈(extractor 등)을 메모리에 그대로 두고
    app.py만 다시 실행할 때가 있음 → 새 함수를 못 찾아 ImportError (12-11 배포 때 발생).
    그럴 때만 한 번 전부 다시 불러옴 (평소에는 다시 불러오지 않음: 오류 종류가 새로 만들어져 꼬이기 때문)."""
    import importlib
    import sys
    for name in ("extractor", "fetcher", "parser", "storage", "calendar_export", "ui_theme"):
        if name in sys.modules:
            importlib.reload(sys.modules[name])


import calendar_export as _calendar_check  # noqa: E402
import extractor as _extractor_check  # noqa: E402
import storage as _storage_check  # noqa: E402

# 주의: 값만 덩그러니 적은 줄은 Streamlit '매직'이 화면에 그대로 찍음 (12-11 배포 때 함수 설명 상자 3개가 맨 위에 보였음)
# → 반드시 if 문 안에서 확인
if not (hasattr(_calendar_check, "day_off_reason") and hasattr(_extractor_check, "list_items")
        and hasattr(_storage_check, "create_share")):
    reload_project_modules()

from extractor import (  # noqa: E402
    EVIDENCE_FIELDS, MAX_IMAGES, MIN_PASTED_TEXT, NOT_STATED, ExtractError, classify_input, extract_info, extract_info_from_images,
    find_urls, list_items, split_documents,
)
from extractor import _fix_contradictions as fix_contradictions  # noqa: E402
from fetcher import fetch_html, fetch_image, fetch_rendered_text, normalize_url  # noqa: E402
from parser import ImageOnlyError, ParseError, ScriptRenderedError, parse_html  # noqa: E402
import storage  # noqa: E402  (SQLite 저장)
from calendar_export import WEEKDAYS, build_ics, day_off_reason, google_calendar_url, last_workday_before  # noqa: E402
from ui_theme import (  # noqa: E402  색·CSS는 ui_theme.py (규칙은 DESIGN.md)
    PAGE_CSS, ACCENT, ACCENT_BG, MUTED, SUBTLE, URGENT, URGENT_BG, SOON, CLOSED,
)


# ── 항목 정의 (ui.py와 동일) ─────────────────────────────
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
# 여러 항목이 이어 쓰인 경우가 많은 칸: 화면에서 목록으로 나눠 보여 줌 (list_items)
LIST_FIELDS = {"participant_eligibility", "major_schedule", "prize_details", "required_documents",
               "other_conditions", "submission_method", "contact_information"}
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


# ── 화면 스타일: ui_theme.py의 CSS ─────────────────────
st.markdown(PAGE_CSS, unsafe_allow_html=True)

# ── 도움 함수 (ui.py와 동일한 규칙) ───────────────────────
def has_value(value) -> bool:
    return bool(value) and str(value).strip() not in ("", NOT_STATED)


def days_left(deadline) -> int | None:
    try:
        return (date.fromisoformat(str(deadline)) - datetime.now(KST).date()).days
    except (TypeError, ValueError):
        return None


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
ss.setdefault("keep_login", False)    # 로그인 유지(30일) 여부. 끄면 30분 쉬면 자동 로그아웃, 탭을 닫으면 로그아웃
ss.setdefault("page", None)           # 따로 여는 화면: "login" / "account"
ss.setdefault("login_fails", 0)       # 이번 접속에서 로그인 실패 횟수
ss.setdefault("box", "전체")          # 왼쪽 보관함 필터
ss.setdefault("view", "카드")         # 보관함 보기 방식 (카드 / 캘린더)
ss.setdefault("cal_month", None)      # 캘린더에서 보고 있는 달 (연, 월)
ss.setdefault("cal_day", None)        # 캘린더에서 누른 날짜 (다른 달로 가면 무시)

# 북마크 버튼으로 들어온 경우: ?url=공고주소 를 받아 바로 분석합니다.
if st.query_params.get("url"):
    ss.pending_url = pick_url(st.query_params.get("url"))
    st.query_params.clear()  # 새로고침할 때마다 다시 분석하지 않도록 주소창에서 지움
# 팀원이 보낸 공유 링크: ?share=코드 → 그 공고를 열어 줌 (저장은 받은 사람이 직접 '저장'을 눌러서)
if st.query_params.get("share"):
    ss.pending_share = st.query_params.get("share")
    st.query_params.clear()


def set_status(text: str, error: bool = False, toast: bool = False) -> None:
    ss.status = (text, error)
    ss.status_fresh = error  # 오류는 다음 화면에서 입력칸 바로 아래에도 한 번 크게 보여 줌 (render_toolbar)
    if toast:
        ss.toast = text  # 저장·삭제·상태 변경은 화면 오른쪽 위 알림으로도 잠깐 보여 줌 (show_toast)


def show_toast() -> None:
    """set_status(toast=True)로 남긴 알림을 한 번 띄웁니다. st.rerun() 뒤에도 보이게 다음 화면에서 띄움."""
    text = ss.pop("toast", None)
    if text:
        st.toast(text)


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
    if (existing or {}).get("memo") and not record.get("memo"):
        record["memo"] = existing["memo"]  # 같은 공고를 다시 분석해 저장해도 메모는 남김
    record.pop("shared", None)  # 공유받은 공고도 저장하면 내 공고
    if existing:
        ss.saved.remove(existing)
    ss.saved.insert(0, record)
    ss.list_ver += 1
    set_status("저장했어요." if not existing else "이미 저장된 공고라 새 내용으로 바꿨어요.", toast=True)


@st.dialog("공고 삭제")
def confirm_delete() -> None:
    record = ss.current
    st.write(f"'{contest_name(record)}'을(를) 삭제할까요?")
    left, right = st.columns(2)
    if left.button("삭제", type="primary", width="stretch"):
        ss.saved = [r for r in ss.saved if r["id"] != record["id"]]
        open_record(None)
        set_status("삭제했어요.", toast=True)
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
        and query in (contest_name(r) + " " + str(r["info"].get("hosting_organization", "")) + " " + r.get("memo", "")).lower()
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
    due = dot_date(info["deadline"]) + " 마감" if days is not None else "마감일 확인 필요"
    status = record.get("status", STATUSES[0])
    status_html = f'<span class="status s{STATUSES.index(status)}">{esc(status)}</span>' if status != STATUSES[0] else ""
    meta = []
    if has_value(info.get("prize_details")):
        meta.append(f'<div><span class="k">상금</span>{esc(prize_summary(info["prize_details"]))}</div>')
    if has_value(info.get("participant_eligibility")):
        meta.append(f'<div><span class="k">대상</span>{esc(shorten(info["participant_eligibility"], 24))}</div>')
    if record.get("memo"):
        meta.append(f'<div><span class="k">메모</span>{esc(shorten(record["memo"].replace(chr(10), " "), 24))}</div>')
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
    evidence = raw["info"].get("evidence")
    if isinstance(evidence, dict):
        info["evidence"] = {k: _as_text(evidence[k]) for k in EVIDENCE_FIELDS if k in evidence}
    fix_contradictions(info)  # 예전에 저장한 공고에도 같은 모순 정리 규칙을 적용
    return {
        "id": _as_text(raw.get("id")) or uuid.uuid4().hex,
        "url": _as_text(raw.get("url")),
        "title": _as_text(raw.get("title")),
        "saved_at": _as_text(raw.get("saved_at")) or None,
        "status": raw.get("status") if raw.get("status") in STATUSES else STATUSES[0],
        **({"example": True, "source": _as_text(raw.get("source"))} if raw.get("example") else {}),
        **({"memo": _as_text(raw.get("memo"))[:storage.MEMO_MAX]} if _as_text(raw.get("memo")) else {}),
        **({"docs_done": storage.clean_docs_done(raw.get("docs_done"))} if storage.clean_docs_done(raw.get("docs_done")) else {}),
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


def saved_json() -> str:
    """내려받기 버튼용 저장 목록 JSON. 버튼을 누를 때만 만들어짐 (st.download_button에 함수로 넘김)."""
    return json.dumps(ss.saved, ensure_ascii=False, indent=2)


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
                       data=saved_json,  # 누를 때만 만듦 (매번 만들면 공고가 많을수록 느려짐)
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


def log_in(username: str, keep: bool = False) -> None:
    """로그인: 계정의 목록을 불러오고, 손님일 때 저장해 둔 공고도 계정으로 옮깁니다.
    keep=True(로그인 유지): 30일 동안 유지. False(공용 PC): 30분 동안 안 누르면 자동 로그아웃, 탭을 닫으면 로그아웃."""
    guest = list(ss.saved)
    ss.user = username
    ss.keep_login = keep
    ss.token = storage.create_session(username, keep=keep)
    ss.token_out = ss.token  # 유지: 브라우저 저장소(localStorage), 안 유지: 이 탭에만(sessionStorage)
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
    ss.user, ss.token, ss.keep_login = None, None, False
    ss.token_out = ""  # 브라우저의 토큰도 지움
    ss.saved = []
    merge_imported(storage.load_records(ss.uid) if ss.uid else [])  # 이 브라우저(손님) 목록으로 돌아감
    ss.db_snapshot = None
    open_record(None)
    set_status(message)


def check_idle_logout() -> None:
    """누를 때마다: 로그인 유지를 안 고른 사람이 30분(storage.IDLE_MINUTES) 넘게 쉬었으면 로그아웃.
    시간은 서버(DB)의 마지막 사용 시각으로 재서 브라우저 쪽 조작으로 피할 수 없음."""
    if not ss.get("user") or not ss.get("token"):
        return
    if storage.session_info(ss.token, touch=True) is None:
        log_out(f"{storage.IDLE_MINUTES}분 동안 사용하지 않아 자동으로 로그아웃했어요.")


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
    # 왼쪽: 로그인·회원가입 카드 / 오른쪽: 로그인하면 좋은 점 (휴대폰에서는 위아래로 쌓임)
    with st.container(key="auth_wrap"):
        form_col, side_col = st.columns([1.05, 1], gap="large")
        with side_col:
            st.markdown(AUTH_SIDE_HTML, unsafe_allow_html=True)
        with form_col, st.container(key="reveal_authbox"):
            _render_auth_forms()


AUTH_SIDE_HTML = (
    '<div class="auth-side">'
    '<div class="auth-side-title">로그인하면 좋은 점</div>'
    '<div class="auth-point"><span class="num">01</span><div><b>어느 기기에서든 같은 보관함</b>'
    '<p>PC에서 저장한 공고를 휴대폰에서도 그대로 볼 수 있어요.</p></div></div>'
    '<div class="auth-point"><span class="num">02</span><div><b>진행 상태와 메모까지 함께</b>'
    '<p>관심 · 지원 예정 · 지원 완료 상태와 내 메모가 계정에 같이 저장돼요.</p></div></div>'
    '<div class="auth-point"><span class="num">03</span><div><b>이메일 없이 가입</b>'
    '<p>아이디와 비밀번호만 있으면 돼요. 비밀번호는 알아볼 수 없게 바꿔서(해시) 저장해요.</p></div></div>'
    '<div class="auth-side-note">로그인하지 않아도 저장한 공고는 이 브라우저에 남아요.</div>'
    '</div>'
)


def _render_auth_forms() -> None:
    st.markdown(
        '<div class="auth-title">auto-spec 계정</div>'
        '<div class="muted small" style="margin:0.25rem 0 0.6rem">로그인하거나 새 계정을 만드세요.</div>',
        unsafe_allow_html=True,
    )
    login_tab, signup_tab = st.tabs(["로그인", "회원가입"])
    with login_tab, st.form("login_form", border=False):
        username = st.text_input("아이디", key="login_id")
        password = st.text_input("비밀번호", type="password", key="login_pw")
        keep = st.checkbox("로그인 유지 (30일, 내 기기에서만)", key="login_keep", help="끄면 30분 동안 아무것도 누르지 않거나 탭을 닫으면 자동으로 로그아웃돼요. 공용 PC에서는 끄세요.")
        submitted = st.form_submit_button("로그인", type="primary", width="stretch")
    if submitted:
        # 실패 횟수는 이 접속(5회)과 서버 기록(아이디당 15분에 10회) 두 곳에서 셈 → 새로고침해도 초기화 안 됨
        if ss.login_fails >= MAX_LOGIN_FAILS or storage.login_locked(username):
            st.error("로그인을 너무 많이 실패했어요. 15분 뒤에 다시 시도해 주세요.")
        elif storage.verify_login(username, password):
            storage.clear_login_failures(username)
            log_in(username.strip().lower(), keep=keep)
            st.rerun()
        else:
            ss.login_fails += 1
            storage.record_login_failure(username)
            st.error("아이디 또는 비밀번호가 맞지 않아요.")

    with signup_tab, st.form("signup_form", border=False):
        new_id = st.text_input("아이디", placeholder="영문 소문자·숫자·밑줄 4~20자", key="signup_id")
        new_pw = st.text_input("비밀번호", type="password", placeholder="8자 이상", key="signup_pw")
        new_pw2 = st.text_input("비밀번호 확인", type="password", key="signup_pw2")
        new_keep = st.checkbox("로그인 유지 (30일, 내 기기에서만)", key="signup_keep", help="끄면 30분 동안 아무것도 누르지 않거나 탭을 닫으면 자동으로 로그아웃돼요. 공용 PC에서는 끄세요.")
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
                log_in(new_id.strip().lower(), keep=new_keep)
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
            f'<div class="muted small">가입일 {esc(joined or "-")} · '
            f'{"로그인 유지 30일" if ss.keep_login else str(storage.IDLE_MINUTES) + "분 동안 쓰지 않으면 자동 로그아웃"}'
            '</div></div></div>',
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
                    ss.token = storage.create_session(ss.user, keep=ss.keep_login)  # 다른 기기는 로그아웃, 이 기기는 유지
                    ss.token_out = ss.token
                    set_status("비밀번호를 바꿨어요. 다른 기기에서는 다시 로그인해야 해요.")
                    st.rerun()

        st.markdown('<div class="section-title" style="margin-top:1.4rem">내 데이터</div>', unsafe_allow_html=True)
        st.download_button("공고 목록 파일로 받기 (JSON)", data=saved_json,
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


# ── 메인: 보관함 (카드 / 캘린더 / 비교) ──────────────────
VIEWS = ["카드", "캘린더", "비교"]
COMPARE_MAX = 3
# 비교표의 줄: (줄 이름, 값을 만드는 함수)
COMPARE_ROWS = [
    ("마감", lambda r: (f'{r["info"]["deadline"].replace("-", ".")} ({dday_text(days_left(r["info"]["deadline"]))})'
                       if days_left(r["info"].get("deadline")) is not None else "확인 필요")),
    ("주최", lambda r: r["info"].get("hosting_organization", NOT_STATED)),
    ("시상 내역", lambda r: r["info"].get("prize_details", NOT_STATED)),  # 비교할 때는 잘라 쓰지 않고 전체
    ("참가 자격", lambda r: r["info"].get("participant_eligibility", NOT_STATED)),
    ("참가 방식", lambda r: team_summary(r["info"]) or r["info"].get("participation_type", NOT_STATED)),
    ("분야", lambda r: r["info"].get("category", NOT_STATED)),
    ("접수 방법", lambda r: r["info"].get("submission_method", NOT_STATED)),
    ("제출 서류", lambda r: r["info"].get("required_documents", NOT_STATED)),
    ("진행 상태", lambda r: r.get("status", STATUSES[0])),
    ("내 메모", lambda r: r.get("memo") or "—"),
]


def render_compare(records: list[dict]) -> None:
    """공고 2~3개를 골라 마감·상금·자격·서류를 나란히 비교 (어느 공고에 지원할지 고를 때)."""
    if len(records) < 2:
        st.markdown('<p class="muted" style="margin-top:1.2rem">비교하려면 공고가 2개 이상 있어야 해요. '
                    '검색이나 분야 필터를 줄여 보세요.</p>', unsafe_allow_html=True)
        return
    names = {r["id"]: contest_name(r) for r in records}
    kept = [i for i in ss.get("compare_ids", []) if i in names]  # 필터로 사라진 공고는 빼고 유지
    picked = st.multiselect(
        f"비교할 공고 (최대 {COMPARE_MAX}개)", list(names), default=kept or list(names)[:2],
        format_func=lambda i: shorten(names[i], 40), max_selections=COMPARE_MAX, key=f"compare_pick_{ss.box}",
    )
    ss.compare_ids = picked
    if len(picked) < 2:
        st.markdown('<p class="muted">공고를 2개 이상 고르세요.</p>', unsafe_allow_html=True)
        return
    chosen = [next(r for r in records if r["id"] == i) for i in picked]
    head = "".join(f"<th>{esc(contest_name(r))}</th>" for r in chosen)
    body = ""
    for label, value_of in COMPARE_ROWS:
        cells = "".join(f"<td>{esc(value_of(r)).replace(chr(10), '<br>')}</td>" for r in chosen)
        body += f'<tr><th scope="row">{esc(label)}</th>{cells}</tr>'
    st.markdown(f'<div class="compare-wrap"><table class="compare"><thead><tr><th></th>{head}</tr></thead>'
                f'<tbody>{body}</tbody></table></div>', unsafe_allow_html=True)
    st.markdown('<div class="muted small" style="margin-top:0.5rem">AI가 정리한 내용이에요. '
                '지원하기 전에 공고 원문에서 꼭 확인하세요.</div>', unsafe_allow_html=True)


def weekly_todos(records: list[dict]) -> dict:
    """이번 주 할 일 요약: 7일 안에 마감되는데 아직 지원하지 않은 공고를 급한 순으로 (교안 5교시 현황 대시보드)."""
    todos, upcoming = [], []
    for record in records:
        days = days_left(record["info"].get("deadline"))
        if days is None or days < 0 or record.get("status") == "지원 완료":
            continue
        (todos if days <= 7 else upcoming).append((days, record))
    todos.sort(key=lambda item: item[0])
    upcoming.sort(key=lambda item: item[0])
    return {
        "todos": todos,
        "today": sum(1 for days, _ in todos if days == 0),
        "planned": sum(1 for _, r in todos if r.get("status") == "지원 예정"),
        "next": upcoming[0] if upcoming else None,
    }


def todo_action(record: dict) -> str:
    if record.get("status") != "지원 예정":
        return "지원할지 정하기"
    ready, total = docs_progress(record)
    if total and ready == total:
        return "서류 준비 완료 · 제출하기"
    return f"서류 {ready}/{total} 준비" if total else "제출 준비"


def render_weekly_brief() -> None:
    brief = weekly_todos(ss.saved)
    todos = brief["todos"]
    with st.container(key="brief"):
        if not todos:
            nxt = brief["next"]
            rest = (f' 다음 마감은 <b>{esc(shorten(contest_name(nxt[1]), 28))}</b> ({dday_text(nxt[0])})예요.'
                    if nxt else "")
            st.markdown(f'<div class="brief-head"><span class="brief-title">이번 주 할 일</span></div>'
                        f'<div class="brief-empty">7일 안에 마감되는 공고가 없어요.{rest}</div>',
                        unsafe_allow_html=True)
            return
        stats = [f"7일 안에 마감 <b>{len(todos)}</b>개"]
        if brief["today"]:
            stats.append(f'오늘 마감 <b class="urgent">{brief["today"]}</b>개')
        if brief["planned"]:
            stats.append(f"지원 예정 <b>{brief['planned']}</b>개")
        st.markdown(f'<div class="brief-head"><span class="brief-title">이번 주 할 일</span>'
                    f'<span class="brief-stats">{" · ".join(stats)}</span></div>', unsafe_allow_html=True)
        for days, record in todos[:3]:
            with st.container(key=f"todo_{record['id']}"):
                st.markdown(
                    f'<div class="todo-row">{badge_html(days)}'
                    f'<span class="todo-name">{esc(shorten(contest_name(record), 36))}</span>'
                    f'<span class="todo-action">{todo_action(record)}</span></div>',
                    unsafe_allow_html=True)
                if st.button("열기", key=f"todo_open_{record['id']}"):
                    if ss.editing:
                        set_status("수정 중에는 다른 공고를 열 수 없어요. 먼저 저장하거나 취소하세요.", error=True)
                    else:
                        open_record(record)
                    st.rerun()
        if len(todos) > 3:
            st.markdown(f'<div class="brief-more">외 {len(todos) - 3}개는 왼쪽 \'마감 임박\'에서 볼 수 있어요.</div>',
                        unsafe_allow_html=True)


def render_archive() -> None:
    if not ss.saved or ss.show_home:
        render_welcome()
        return

    category = ss.get("category")
    title = ss.box + (f" · {category}" if category else "")
    # 보기 버튼이 3개(카드·캘린더·비교)라 좁은 화면에서도 잘리지 않게 검색칸은 다음 줄 전체로
    head, view_col = st.columns([3, 2.2], vertical_alignment="center")
    head.markdown(f'<div class="page-title">{esc(title)}</div>', unsafe_allow_html=True)
    # 칸을 꽉 채워서 오른쪽 끝선이 아래(검색칸·예시 안내·캘린더 이동 버튼)와 맞게
    view = view_col.segmented_control("보기", VIEWS, key="view", label_visibility="collapsed",
                                      width="stretch") or "카드"
    query = st.text_input("검색", placeholder="이름·주최·메모 검색", label_visibility="collapsed")

    examples = [r for r in ss.saved if r.get("example")]
    if examples:
        with st.container(key="example_banner"):  # 회색 안내 상자 안 오른쪽 끝에 '예시 지우기'
            note_col, clear_col = st.columns([5, 1.1], vertical_alignment="center")
        note_col.markdown(
            f'<div class="example-note">실제 공모전 사이트의 IT 공고 {len(examples)}개를 예시로 넣어 두었어요. '
            '마감이 지나면 "마감"으로 옮겨져요.</div>', unsafe_allow_html=True)
        with clear_col, st.container(key="clear_examples"):
            st.button("예시 지우기", width="stretch", on_click=clear_examples)

    if ss.box == "전체" and not category and not query:
        render_weekly_brief()

    records = sorted_records(query, ss.box, category)
    if view == "캘린더":
        render_calendar(records)
        return
    if view == "비교":
        render_compare(records)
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


def deadline_date(record: dict) -> date | None:
    try:
        return date.fromisoformat(record["info"].get("deadline", ""))
    except ValueError:
        return None


def calendar_events(records: list[dict]) -> list[dict]:
    """달력 파일에 넣을 공고: 마감일이 오늘 이후인 것만 (지난 마감은 달력에 넣어도 쓸모없음)."""
    today = datetime.now(KST).date()
    events = []
    for record in records:
        due = deadline_date(record)
        if due and due >= today:
            host = record["info"].get("hosting_organization")
            events.append({"uid": record.get("id") or uuid.uuid4().hex, "title": contest_name(record), "day": due,
                           "url": record.get("url", ""), "host": host if has_value(host) else ""})
    return events


def render_calendar_export(record: dict) -> None:
    """상세 화면 '달력에 추가' 메뉴: 구글 캘린더 바로 추가 / .ics 파일 받기."""
    events = calendar_events([record])
    if not events:
        st.caption("마감일이 지나서 달력에 넣을 수 없어요.")
        return
    event = events[0]
    st.link_button("구글 캘린더에 추가 ↗", google_calendar_url(event["title"], event["day"], event["url"], event["host"]),
                   width="stretch")
    st.download_button("달력 파일 받기 (.ics)", data=build_ics([event]), file_name="contest-deadline.ics",
                       mime="text/calendar", width="stretch", key=f"ics_{event['uid']}")
    st.caption("아이폰·갤럭시·아웃룩은 받은 파일을 열면 일정에 추가돼요. 마감 전날·당일 아침 알림도 함께 들어가요.")


def render_calendar_day(year: int, month: int, day: int, day_records: list[dict], today: date,
                        picked: date | None) -> None:
    """달력 한 칸. 칸 전체를 덮는 투명 버튼(카드와 같은 방식)을 누르면 그 날짜를 고릅니다. 다시 누르면 해제."""
    if day == 0:
        st.markdown('<div class="cal-cell empty"></div>', unsafe_allow_html=True)
        return
    this_day = date(year, month, day)
    chips = "".join(
        f'<div class="cal-chip {deadline_state(days_left(r["info"]["deadline"]))}">'
        f'{esc(shorten(contest_name(r), 14))}</div>'
        for r in day_records[:3]
    )
    if len(day_records) > 3:
        chips += f'<div class="cal-more">+{len(day_records) - 3}</div>'
    classes = "cal-cell" + (" today" if this_day == today else "") + (" picked" if this_day == picked else "")
    with st.container(key=f"calday_{day}"):
        st.markdown(f'<div class="{classes}"><div class="cal-day">{day}</div>{chips}</div>', unsafe_allow_html=True)
        if st.button(f"{month}월 {day}일", key=f"calpick_{day}"):
            ss.cal_day = None if this_day == picked else this_day
            st.rerun()


def render_calendar(records: list[dict]) -> None:
    """마감일 달력. 날짜 칸에 그날 마감인 공고 이름을 보여 주고, 날짜를 누르면 아래에 그날 공고 카드를 둡니다."""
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
        due = deadline_date(record)
        if due and (due.year, due.month) == (year, month):
            by_day.setdefault(due.day, []).append(record)

    picked = ss.cal_day if ss.cal_day and (ss.cal_day.year, ss.cal_day.month) == (year, month) else None
    week_names = "".join(f'<div class="cal-head">{name}</div>' for name in "일월화수목금토")
    with st.container(key="cal_grid", gap=None):
        st.markdown(f'<div class="cal-week-head">{week_names}</div>', unsafe_allow_html=True)
        for week in calendar.Calendar(firstweekday=6).monthdayscalendar(year, month):  # 일요일부터
            for col, day in zip(st.columns(7, gap=None), week):
                with col:
                    render_calendar_day(year, month, day, by_day.get(day, []), today, picked)

    if picked is None:
        st.markdown('<p class="muted small" style="margin-top:1rem">날짜를 누르면 그날 마감인 공고가 여기에 나와요.</p>',
                    unsafe_allow_html=True)
    else:
        day_records = by_day.get(picked.day, [])
        # 날짜마다 다른 key: 다른 날을 누르면 새 상자로 그려져 나타나는 움직임(CSS reveal)이 다시 보임
        with st.container(key=f"reveal_calday_{picked.isoformat()}"):
            st.markdown(f'<div class="section-title" style="margin-top:1.2rem">'
                        f'{picked.month}월 {picked.day}일 마감 {len(day_records)}개</div>', unsafe_allow_html=True)
            if day_records:
                render_grid(day_records)
            else:
                st.markdown('<p class="muted small">이 날 마감인 공고가 없어요.</p>', unsafe_allow_html=True)
    no_date = sum(1 for r in records if days_left(r["info"].get("deadline")) is None)
    if no_date:
        st.markdown(f'<p class="muted small">마감일이 없는 공고 {no_date}개는 달력에 표시되지 않아요.</p>',
                    unsafe_allow_html=True)

    upcoming = calendar_events(records)
    if upcoming:
        st.download_button(f"남은 마감일 {len(upcoming)}개를 내 달력으로 (.ics)", data=build_ics(upcoming),
                           file_name="contest-deadlines.ics", mime="text/calendar", key="ics_all")
        st.caption("구글 캘린더는 PC에서 설정 → 가져오기, 휴대폰·아웃룩은 받은 파일을 열면 추가돼요. "
                   "마감 전날·당일 아침 알림이 함께 들어가요. 새로 저장한 공고는 다시 받아야 반영돼요.")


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


def dot_date(iso: str) -> str:
    """'2026-12-20' → '2026.12.20(일)' (요일까지 보여야 주말 마감이 바로 보임)."""
    day = date.fromisoformat(iso)
    return f"{iso.replace('-', '.')}({WEEKDAYS[day.weekday()]})"


def holiday_note(iso: str) -> str:
    """마감일이 주말·공휴일이면 '일요일 마감 · 문의·서류 발급은 12.18(금)까지' 안내. 평일이면 빈 문자열."""
    day = date.fromisoformat(iso)
    reason = day_off_reason(day)
    if not reason:
        return ""
    prev = last_workday_before(day)
    return f"{reason} 마감 · 주최 측 문의·서류 발급은 {prev.month}.{prev.day}({WEEKDAYS[prev.weekday()]})까지"


def render_summary(info: dict) -> None:
    """제목 아래 요약 카드 4개: 마감 / 총상금 / 참가 방식 / 참가 대상."""
    days = days_left(info.get("deadline"))
    fg, _ = BADGE_STYLE[deadline_state(days)]
    if days is None:
        due = "마감일 확인 필요"
    else:
        due = "마감 " + info["deadline"].replace("-", ".")
        due += " · 마감됐어요" if days < 0 else " · 오늘 마감" if days == 0 else ""
    unverified = evidence_of(info).get("deadline") == "" and days is not None
    day_off = holiday_note(info["deadline"]) if days is not None and days >= 0 else ""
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
        f'<div class="dday" style="color:{fg}">{dday_text(days)}</div><div class="label" style="margin:0.2rem 0 0">{esc(due)}</div>'
        + ('<div class="evidence warn" style="margin-top:0.3rem">원문에서 날짜 확인 필요</div>' if unverified else "")
        + (f'<div class="day-off">{esc(day_off)}</div>' if day_off else "")
        + '</div>'
        + cell("상금", prize_summary(prize), prize_full)
        + cell("참가 방식", team_summary(info), team_summary(info))
        + cell("참가 대상", eligibility, eligibility)
        + '</div>',
        unsafe_allow_html=True,
    )


def render_actions(record: dict, info: dict) -> None:
    """왼쪽: 열기·복사 버튼을 빈칸 없이 차례로 / 오른쪽: 수정·저장·삭제."""
    cols = st.columns([1.5, 1.1, 1.1, 1.1, 1.0, 0.9, 0.9], vertical_alignment="center")
    left = iter(cols[:4])

    apply_url = find_apply_url(info)
    if apply_url:
        next(left).link_button("접수 페이지 열기", apply_url, type="primary", width="stretch")
    if record.get("url"):
        # 접수 버튼이 없을 때는 '공고 원문'이 가장 중요한 버튼이라 옅은 파란색으로 강조
        with next(left), st.container(key="act_origin_main" if not apply_url else "act_origin"):
            st.link_button("공고 원문 ↗", record["url"], width="stretch")
    with next(left).popover("복사·공유", width="stretch"):
        st.caption("정리 내용")
        _copy_button(text=copy_text(record), label="정리 내용 복사", key="copy_summary", default=None)
        st.code(copy_text(record), language=None)
        if not record.get("sample"):
            render_share(record)
    if deadline_date(record):
        with next(left).popover("달력", width="stretch", help="마감일을 구글 캘린더·휴대폰 달력에 추가"):
            render_calendar_export(record)

    if record.get("sample"):
        cols[6].markdown('<div class="muted small" style="text-align:right;white-space:nowrap">샘플 데이터</div>',
                         unsafe_allow_html=True)
        return
    if cols[5].button("수정", width="stretch"):
        ss.editing = True
        st.rerun()
    if record.get("id"):
        with cols[6], st.container(key="act_delete"):  # 평소엔 회색 글자, 마우스를 올리면 빨간색
            if st.button("삭제", width="stretch"):
                confirm_delete()
    elif cols[6].button("저장", type="primary", width="stretch"):
        save_current()
        st.rerun()


SHARE_LIMIT = 20  # 한 접속에서 만들 수 있는 공유 링크 수 (데이터베이스 보호)


def share_url(code: str) -> str:
    """지금 접속한 사이트 주소 + ?share=코드 (로컬이면 localhost, 배포면 streamlit.app 주소가 됨)."""
    base = (st.context.url or "").split("?")[0].rstrip("/")
    return f"{base}/?share={code}"


def render_share(record: dict) -> None:
    """팀원에게 보낼 링크: 공고 내용만 보내고 내 메모·서류 체크·진행 상태는 보내지 않음. 30일 동안 열림."""
    st.markdown('<div class="small" style="font-weight:600;margin-top:0.4rem">팀원에게 링크로 보내기</div>'
                f'<div class="small muted">링크를 받은 사람은 로그인 없이 이 정리 결과를 보고, 자기 보관함에 저장할 수 있어요. '
                f'내 메모·서류 체크·진행 상태는 보내지 않아요. {storage.SHARE_DAYS}일 동안 열려요.</div>',
                unsafe_allow_html=True)
    key = f"share_code_{record.get('id') or record.get('url')}"
    if ss.get(key):
        _copy_button(text=share_url(ss[key]), label="링크 복사", key="copy_share", default=None)
        st.code(share_url(ss[key]), language=None)
        return
    if st.button("공유 링크 만들기", key="make_share", width="stretch"):
        if ss.get("share_count", 0) >= SHARE_LIMIT:
            set_status(f"한 번 접속에 공유 링크는 {SHARE_LIMIT}개까지 만들 수 있어요.", error=True)
        else:
            try:
                ss[key] = storage.create_share(record)
                ss.share_count = ss.get("share_count", 0) + 1
            except Exception as error:  # noqa: BLE001
                set_status(f"공유 링크를 만들지 못했어요 ({type(error).__name__}). 잠시 후 다시 시도해 주세요.", error=True)
        st.rerun()


def open_pending_share() -> None:
    """공유 링크로 들어온 경우 그 공고를 상세 화면으로 엶 (아직 저장 전이라 '저장' 버튼이 보임)."""
    code = ss.pop("pending_share", None)
    if not code:
        return
    shared = storage.load_share(code)
    if not shared:
        set_status("공유 링크가 없거나 기한(30일)이 지났어요. 보낸 사람에게 다시 요청해 주세요.", error=True)
        return
    record = normalize_record({**shared, "id": "tmp"})
    if record is None:
        set_status("공유 링크의 내용을 읽지 못했어요.", error=True)
        return
    record.pop("id")
    if not re.match(r"https?://", record.get("url") or "", re.IGNORECASE):
        record["url"] = ""  # 공유 내용은 남이 만든 것이라 'javascript:' 같은 주소는 버림 ('공고 원문' 버튼에 쓰임)
    record["shared"] = True
    open_record(record)
    ss.show_home = False
    set_status("팀원이 공유한 공고예요. 내 보관함에 넣으려면 '저장'을 누르세요.")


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
    set_status(f"'{record['status']}'(으)로 바꿨어요.", toast=True)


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


def save_memo(record: dict) -> None:
    memo = (ss.get(f"memo_{record['id']}") or "").strip()[:storage.MEMO_MAX]
    if memo:
        record["memo"] = memo
    else:
        record.pop("memo", None)
    set_status("메모를 저장했어요." if memo else "메모를 지웠어요.")


def render_memo(record: dict) -> None:
    """저장한 공고마다 남기는 내 메모 (예: 팀원 구함, 포트폴리오 3개 준비). 데이터베이스에 함께 저장."""
    if not record.get("id"):
        return
    key = f"memo_{record['id']}"
    if key not in ss:
        ss[key] = record.get("memo", "")
    label_col, memo_col = st.columns([1, 5])
    label_col.markdown('<div class="muted small" style="margin-top:0.5rem">내 메모</div>', unsafe_allow_html=True)
    memo_col.text_area("내 메모", key=key, height=80, max_chars=storage.MEMO_MAX, label_visibility="collapsed",
                       placeholder="준비할 것, 팀원, 아이디어 등을 적어 두세요. 칸 밖을 누르면 저장돼요.",
                       on_change=save_memo, args=(record,))


def doc_items(text) -> list[str]:
    return split_documents(text)[:storage.DOCS_MAX]


def docs_progress(record: dict) -> tuple[int, int]:
    """(준비 마친 서류 수, 전체 서류 수). 서류 목록이 없으면 (0, 0)."""
    items = doc_items(record["info"].get("required_documents"))
    done = set(record.get("docs_done") or [])
    return sum(1 for item in items if item in done), len(items)


def toggle_doc(record: dict, item: str, key: str) -> None:
    done = [d for d in (record.get("docs_done") or []) if d != item]
    if ss.get(key):
        done.append(item)
    if done:
        record["docs_done"] = done
    else:
        record.pop("docs_done", None)
    ready, total = docs_progress(record)
    set_status(f"제출 서류 {ready}/{total} 준비" + (" — 모두 준비했어요!" if ready == total else ""), toast=ready == total)


def render_docs_checklist(record: dict) -> None:
    """제출 서류를 체크 칸으로: 무엇을 준비했는지 공고마다 저장 (이번 주 할 일에도 'n/m' 표시)."""
    if not record.get("id") or record.get("sample"):
        return
    items = doc_items(record["info"].get("required_documents"))
    if not items:
        return
    ready, total = docs_progress(record)
    done = set(record.get("docs_done") or [])
    label_col, list_col = st.columns([1, 5])
    label_col.markdown(f'<div class="muted small" style="margin-top:0.35rem">제출 서류<br>'
                       f'<b class="docs-count{" all" if ready == total else ""}">{ready}/{total}</b> 준비</div>',
                       unsafe_allow_html=True)
    with list_col, st.container(key="docs_check"):
        for i, item in enumerate(items):
            key = f"doc_{record['id']}_{i}"
            if key not in ss:
                ss[key] = item in done
            st.checkbox(item, key=key, on_change=toggle_doc, args=(record, item, key))


def evidence_of(info: dict) -> dict:
    """원문 근거 {항목: 확인된 문장 또는 ""(확인 필요)}. 근거 기록이 없는 공고는 빈 dict."""
    evidence = info.get("evidence")
    return evidence if isinstance(evidence, dict) else {}


def evidence_html(info: dict, key: str, label: str = "원문") -> str:
    """원문 근거 한 줄. 근거 기록이 없는 항목(예전 공고·포스터·직접 고친 항목)은 아무것도 보이지 않음."""
    evidence = evidence_of(info)
    if key not in evidence or not has_value(info.get(key)):
        return ""
    quote = evidence[key]
    if quote:
        return f'<div class="evidence">{label} “{esc(quote)}”</div>'
    return '<div class="evidence warn">확인 필요: 원문에서 이 내용을 찾지 못했어요. 공고 원문에서 확인하세요.</div>'


def value_html(key: str, value) -> str:
    """항목 값: 여러 개가 이어 쓰였으면 목록으로, 'OO: 값'의 OO는 굵게. 하나뿐이면 글 그대로."""
    items = list_items(value) if key in LIST_FIELDS else []
    if len(items) < 2:
        return esc(value)
    rows = []
    for item in items:
        m = re.match(r"([^:：]{1,16})[:：]\s*(.+)", item)
        rows.append(f"<li><b>{esc(m.group(1).strip())}</b> {esc(m.group(2))}</li>" if m else f"<li>{esc(item)}</li>")
    return f'<ul class="vlist">{"".join(rows)}</ul>'


def render_sections(info: dict) -> None:
    parts, shown_any = [], False
    for section, keys in SECTIONS:
        present = [k for k in keys if has_value(info.get(k))]
        if not present:
            continue
        shown_any = True
        rows = "".join(
            f'<tr><td class="k">{LABELS[k]}</td>'
            f'<td class="v">{link_lines_html(info[k]) if k in LINK_FIELDS else value_html(k, info[k])}'
            f'{evidence_html(info, k)}{evidence_html(info, "deadline", "마감일 원문") if k == "contest_period" else ""}'
            '</td></tr>'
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
        evidence = evidence_of(info)
        for key in EVIDENCE_FIELDS:  # 직접 고친 항목은 AI 근거가 더는 맞지 않으므로 근거 표시를 뺌
            if key in evidence and (values.get(key) or NOT_STATED) != info.get(key):
                del evidence[key]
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
    # 공고마다 다른 key: 다른 공고를 열면 새 상자로 그려져 나타나는 움직임(CSS reveal)이 보임
    rid = ss.current.get("id") or f"new{abs(hash(ss.current.get('url') or ''))}"
    with st.container(key="detail_wrap"), st.container(key=f"reveal_detail_{rid}"):  # 읽기 폭 860px (CSS)
        _render_detail(ss.current)


def _render_detail(record: dict) -> None:
    info = record["info"]
    if not ss.editing:
        st.button("← 보관함으로" if ss.saved else "← 처음 화면으로", key="back", on_click=back_to_archive)
    if record.get("shared") and not record.get("id"):
        st.markdown('<div class="shared-note">팀원이 링크로 공유한 공고예요. 아래 <b>저장</b>을 누르면 내 보관함에 들어가요.</div>',
                    unsafe_allow_html=True)
    render_header(record, info)
    if ss.editing:
        st.write("")
        render_edit_form(record, info)
        return
    render_summary(info)
    render_key_summary(info)
    render_actions(record, info)
    render_status_picker(record)
    render_docs_checklist(record)
    render_memo(record)
    if not record.get("sample"):
        st.markdown(
            '<div class="ai-note">AI가 공고를 읽고 정리한 내용이라 틀릴 수 있어요. '
            '중요한 항목 아래에는 근거가 된 <b>원문 문장</b>을 붙였고, 원문에서 찾지 못한 항목은 '
            '<b>확인 필요</b>로 표시했어요. 그 항목은 <b>공고 원문</b>에서 꼭 확인하세요. '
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
# 항상 보이는 '복사' 버튼 (정리 내용·공유 링크). 클립보드가 막힌 브라우저에서도 복사되도록 예비 방법 포함
_copy_button = components.declare_component(
    "copy_button", path=str(Path(__file__).parent / "components" / "copy_button")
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
    # 바뀌었을 때만 브라우저로 보냄: 전에는 버튼 하나 누를 때마다 목록 전체(공고 10개 ≈ 19KB)를 다시 보냈음
    if payload is not None and payload == ss.get("browser_snapshot"):
        payload = None
    elif payload is not None:
        ss.browser_snapshot = payload
    with st.container(key="storage_box"):
        result = _local_storage(save=payload, token=ss.token_out, keep=ss.keep_login, key="local_storage", default=None)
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
        session = storage.session_info(token, touch=True)
        if session:
            ss.user, ss.token = session[0], token
            ss.keep_login = session[1]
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
check_idle_logout()
open_pending_share()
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
show_toast()
sync_browser_storage()
