"""parser.py: 본문 찾기, 포스터 공고, 자바스크립트로 그리는 사이트."""
import pytest

from parser import ImageOnlyError, ParseError, parse_html

NOTICE = """
<html><head><title>2026 테스트 공모전</title></head><body>
<nav>메뉴 홈 공모전 대외활동</nav>
<article>
  <h1>2026 테스트 공모전</h1>
  <p>참가 자격: 대학생 누구나 지원 가능</p>
  <p>접수 기간: 2026.11.01 ~ 2026.12.31</p>
  <p>시상 내역: 대상 1팀 100만원, 최우수상 2팀 50만원</p>
  <p>제출 서류: 참가 신청서, 기획서</p>
  <a href="https://example.com/apply">온라인 접수하기</a>
</article>
<footer>회사 소개 개인정보처리방침</footer>
</body></html>
"""


def test_normal_notice_keeps_body_and_drops_menus():
    title, body = parse_html(NOTICE, "https://contest.example/view/1")
    assert title == "2026 테스트 공모전"
    assert "참가 자격" in body and "시상 내역" in body
    assert "개인정보처리방침" not in body
    assert "온라인 접수하기: https://example.com/apply" in body


def test_poster_only_notice_raises_image_only_with_images():
    html = ('<html><head><title>포스터 공고</title></head><body><article>'
            '<img src="/upload/poster.jpg"></article></body></html>')
    with pytest.raises(ImageOnlyError) as info:
        parse_html(html, "https://contest.example/view/2")
    assert info.value.title == "포스터 공고"
    assert info.value.images == ["https://contest.example/upload/poster.jpg"]
    assert isinstance(info.value, ParseError)  # 데스크톱·터미널 버전은 ParseError로 받음


def test_script_rendered_site_is_reported_instead_of_analyzing_site_description():
    """씽굿처럼 HTML에 사이트 소개(meta)만 있는 페이지."""
    html = ('<html><head><title>공모전 - 사이트</title>'
            '<meta name="description" content="대학생 공모전 사이트의 공모전 카테고리. 접수중 공모를 분야별로 '
            '탐색하고 참가 기회를 놓치지 마세요. 서포터즈 모집, 아이디어, 디자인 공모 일정 확인">'
            '</head><body><div id="app"></div></body></html>')
    with pytest.raises(ParseError, match="따로 불러와서"):
        parse_html(html, "https://contest.example/view/3")


def test_rejects_non_string():
    with pytest.raises(ParseError):
        parse_html(b"<html></html>")


def test_script_rendered_error_is_a_parse_error():
    from parser import ScriptRenderedError
    assert issubclass(ScriptRenderedError, ParseError)  # 데스크톱·터미널은 ParseError로 그대로 받음


def test_site_visitor_area_below_notice_is_cut():
    """4차 평가: 링커리어 공고 아래 방문자 질문('4명이하의 팀원모집하여 … 가능할까요?')이 공고 조건으로 읽히던 문제."""
    html = """<html><head><title>테스트 공모전</title></head><body><main>
    <p>참가 자격: 대학생 누구나 지원 가능</p><p>접수 기간: 2026.11.01 ~ 2026.12.31</p>
    <p>시상 내역: 대상 1팀 100만원, 최우수상 2팀 50만원</p><p>제출 서류: 참가 신청서, 기획서</p>
    <p>문의: contest@example.com</p>
    <p>허위·과장·오류 내용이 있다면 신고해주세요.</p>
    <p>실시간 관심 현황</p><p>팀원 모집해요!</p><p>4명이하의 팀원모집하여 Track01 로 신청이 가능할까요?</p>
    </main></body></html>"""
    _, body = parse_html(html, "https://linkareer.com/activity/1")
    assert "contest@example.com" in body
    assert "가능할까요" not in body and "팀원 모집" not in body and "신고" not in body


def test_faq_and_comment_headings_inside_notice_are_kept():
    """5차 평가: 공고 안 'Q&A'·'댓글' 소제목에서 본문이 잘려 마감·문의가 빠지던 문제."""
    from parser import _cut_site_area
    text = "공모 안내\n참가 대상: 대학생\nQ&A\nQ. 팀 참가 가능?\nA. 4명까지\n댓글\n접수 마감 12월 20일"
    assert _cut_site_area(text) == text
    assert _cut_site_area("공모 안내\n문의: a@b.c\n담당자 Q&A (3)\n방문자 질문") == "공모 안내\n문의: a@b.c"


def test_linkareer_organization_name_becomes_host_line():
    """5차 평가: 링커리어가 제목 아래에만 적는 기관명(국토교통부)을 주최로 쓰지 못하던 문제."""
    page = """<html><head><title>AI 공모전</title></head><body><h2 class="organization-name">국토교통부</h2><main>
    <p>참가 자격: 대학생 누구나 지원 가능</p><p>접수 기간: 2026.11.01 ~ 2026.12.31</p>
    <p>시상 내역: 대상 1팀 100만원, 최우수상 2팀 50만원</p><p>제출 서류: 참가 신청서, 기획서</p>
    </main></body></html>"""
    _, body = parse_html(page, "https://linkareer.com/activity/1")
    assert body.startswith("주최: 국토교통부")
    _, body = parse_html(page.replace("<p>참가 자격", "<p>주최: LH</p><p>참가 자격"), "https://linkareer.com/activity/1")
    assert "주최: 국토교통부" not in body  # 본문에 주최가 있으면 본문을 따름
