"""마감일을 내 달력(구글·애플·아웃룩)으로 보내기.

- .ics 파일: 표준 달력 파일. 휴대폰·아웃룩·구글 캘린더 모두 가져올 수 있음.
  마감 하루 전·당일 오전 9시 알림을 넣어 둠 (애플·아웃룩은 이 알림을 따르고, 구글은 자기 기본 알림을 씀).
- 구글 캘린더 링크: 공고 하나를 바로 구글 캘린더 '일정 추가' 화면으로 엶. 저장은 사용자가 직접 누름.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlencode

PRODID = "-//auto-spec//공모전 마감일//KO"


def _escape(text: str) -> str:
    """RFC 5545 글자 규칙: 역슬래시·쉼표·세미콜론·줄바꿈을 이스케이프."""
    return (text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\r\n", "\n").replace("\n", "\\n"))


def _fold(line: str) -> str:
    """한 줄이 75바이트를 넘으면 접음(다음 줄은 공백으로 시작). 한글이 중간에 잘리지 않게 글자 단위로 셈."""
    out, current, size = [], "", 0
    for ch in line:
        width = len(ch.encode("utf-8"))
        if size + width > (75 if not out else 74):
            out.append(current)
            current, size = "", 0
        current += ch
        size += width
    out.append(current)
    return "\r\n ".join(out)


def _description(url: str, host: str) -> str:
    parts = [f"주최: {host}" if host else "", f"공고: {url}" if url else "", "auto-spec에서 보냄"]
    return "\n".join(p for p in parts if p)


def build_ics(events: list[dict], now: datetime | None = None) -> str:
    """events: [{"uid", "title", "day": date, "url", "host"}] → .ics 글자.

    마감일 하루 종일 일정으로 넣음 (DTEND는 다음 날 — 하루 종일 일정의 표준 표기).
    """
    stamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", f"PRODID:{PRODID}", "CALSCALE:GREGORIAN",
             "METHOD:PUBLISH", "X-WR-CALNAME:공모전 마감일"]
    for event in events:
        day: date = event["day"]
        lines += [
            "BEGIN:VEVENT",
            f"UID:{event['uid']}@auto-spec",
            f"DTSTAMP:{stamp}",
            f"DTSTART;VALUE=DATE:{day:%Y%m%d}",
            f"DTEND;VALUE=DATE:{day + timedelta(days=1):%Y%m%d}",
            f"SUMMARY:{_escape('[마감] ' + event['title'])}",
            f"DESCRIPTION:{_escape(_description(event.get('url', ''), event.get('host', '')))}",
            *([f"URL:{event['url']}"] if event.get("url") else []),
            "TRANSP:TRANSPARENT",  # 하루 종일 '바쁨'으로 막지 않음
            # 하루 종일 일정 기준: -PT15H = 전날 오전 9시, PT9H = 당일 오전 9시
            "BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_escape('내일 마감: ' + event['title'])}",
            "TRIGGER:-PT15H", "END:VALARM",
            "BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_escape('오늘 마감: ' + event['title'])}",
            "TRIGGER:PT9H", "END:VALARM",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(line) for line in lines) + "\r\n"


def google_calendar_url(title: str, day: date, url: str = "", host: str = "") -> str:
    """구글 캘린더 '일정 추가' 화면 주소. 열기만 하고 저장은 사용자가 누름."""
    query = {
        "action": "TEMPLATE",
        "text": f"[마감] {title}",
        "dates": f"{day:%Y%m%d}/{day + timedelta(days=1):%Y%m%d}",
        "details": _description(url, host),
    }
    return "https://calendar.google.com/calendar/render?" + urlencode(query)
