"""ui_theme: 줄인 CSS가 Streamlit 마크다운에서 그대로 적용될 모양인지 (12-11 경량화)."""
from ui_theme import PAGE_CSS


def test_page_css_is_minified_but_intact():
    assert PAGE_CSS.startswith("<style>\n") and PAGE_CSS.endswith("</style>")
    assert "/*" not in PAGE_CSS  # 주석 제거
    assert PAGE_CSS.count("{") == PAGE_CSS.count("}")
    assert "\n\n" not in PAGE_CSS  # 빈 줄이 있으면 마크다운이 <style> 블록을 거기서 끊음
    assert len(PAGE_CSS.encode()) < 27000  # 원본 약 33KB
    assert 'content:""' in PAGE_CSS.replace(" ", "")  # 따옴표 안 값은 남김


def test_weekly_todo_row_is_clickable_and_does_not_overlap():
    css = PAGE_CSS.replace(" ", "")
    # 겹침 버튼 칸이 Streamlit 기본 너비(16px)를 풀고 줄 전체를 덮어야 줄 어디를 눌러도 열림 (12-12)
    assert '[class*="st-key-todo_open_"]{position:absolute!important;inset:0' in css
    assert "width:auto!important" in css.split('[class*="st-key-todo_open_"]{', 1)[1].split("}", 1)[0]
    # 할 일 상자 안 글 상자의 -16px 아래 여백을 없애야 마우스를 올린 줄 배경이 제목을 덮지 않음
    assert '.st-key-brief[data-testid="stMarkdownContainer"]{margin-bottom:0}' in css
