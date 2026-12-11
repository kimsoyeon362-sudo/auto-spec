"""마감일 달력 파일(.ics)과 구글 캘린더 링크."""
from datetime import date, datetime, timezone
from urllib.parse import parse_qs, urlparse

from calendar_export import build_ics, google_calendar_url

EVENT = {"uid": "abc", "title": "AI, 데이터; 공모전", "day": date(2027, 1, 10),
         "url": "https://contest.example/1", "host": "한국데이터진흥원"}


def unfold(ics: str) -> str:
    return ics.replace("\r\n ", "")


def test_ics_has_all_day_deadline_with_reminders():
    ics = build_ics([EVENT], now=datetime(2026, 12, 9, tzinfo=timezone.utc))
    assert ics.startswith("BEGIN:VCALENDAR\r\n") and ics.endswith("END:VCALENDAR\r\n")
    text = unfold(ics)
    assert "DTSTART;VALUE=DATE:20270110" in text and "DTEND;VALUE=DATE:20270111" in text
    assert r"SUMMARY:[마감] AI\, 데이터\; 공모전" in text  # 쉼표·세미콜론 이스케이프
    assert "UID:abc@auto-spec" in text and "URL:https://contest.example/1" in text
    assert r"주최: 한국데이터진흥원\n공고: https://contest.example/1" in text  # 줄바꿈은 \n 글자로
    assert text.count("BEGIN:VALARM") == 2 and "TRIGGER:-PT15H" in text


def test_ics_long_korean_lines_fold_within_75_bytes():
    ics = build_ics([{**EVENT, "title": "아주 긴 공모전 이름 " * 10}])
    assert all(len(line.encode("utf-8")) <= 75 for line in ics.split("\r\n"))
    assert "아주 긴 공모전 이름 " * 10 in unfold(ics)  # 접어도 글자는 그대로


def test_google_calendar_link_is_all_day_event():
    query = parse_qs(urlparse(google_calendar_url("AI 공모전", date(2027, 1, 10), "https://x.example")).query)
    assert query["action"] == ["TEMPLATE"] and query["dates"] == ["20270110/20270111"]
    assert query["text"] == ["[마감] AI 공모전"] and "https://x.example" in query["details"][0]


def test_weekend_and_holiday_deadlines():
    from datetime import date
    from calendar_export import day_off_reason, last_workday_before
    assert day_off_reason(date(2026, 12, 20)) == "일요일"
    assert day_off_reason(date(2026, 12, 25)) == "성탄절"
    assert day_off_reason(date(2026, 12, 21)) == ""
    # 추석 연휴(9/24~26) 바로 뒤 일요일 마감 → 전 평일은 9/23(수)
    assert last_workday_before(date(2026, 9, 27)) == date(2026, 9, 23)
