"""ui_theme: 줄인 CSS가 Streamlit 마크다운에서 그대로 적용될 모양인지 (12-11 경량화)."""
from ui_theme import PAGE_CSS


def test_page_css_is_minified_but_intact():
    assert PAGE_CSS.startswith("<style>\n") and PAGE_CSS.endswith("</style>")
    assert "/*" not in PAGE_CSS  # 주석 제거
    assert PAGE_CSS.count("{") == PAGE_CSS.count("}")
    assert "\n\n" not in PAGE_CSS  # 빈 줄이 있으면 마크다운이 <style> 블록을 거기서 끊음
    assert len(PAGE_CSS.encode()) < 27000  # 원본 약 33KB
    assert 'content:""' in PAGE_CSS.replace(" ", "")  # 따옴표 안 값은 남김
