"""fetcher.py: 내부 주소 차단, 리다이렉트 차단."""
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

import fetcher


@pytest.mark.parametrize("url", [
    "http://localhost:8501",
    "http://127.0.0.1",
    "http://169.254.169.254/latest/meta-data",  # 클라우드 서버 내부 정보 주소
    "http://10.0.0.1",
    "http://192.168.0.1",
    "http://[::1]/",
    "http://0.0.0.0",
])
def test_internal_addresses_are_blocked(url):
    with pytest.raises(ValueError, match="내부 네트워크"):
        fetcher._ensure_public_host(url)


@pytest.mark.parametrize("url", ["ftp://example.com", "file:///C:/Windows", "https://"])
def test_non_web_urls_are_rejected(url):
    with pytest.raises(ValueError):
        fetcher.fetch_html(url)


def test_redirect_to_internal_address_is_blocked(monkeypatch):
    """공개 사이트가 내부 주소로 넘겨 보내는 경우도 막아야 합니다."""

    class Redirect(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", "http://169.254.169.254/latest/meta-data")
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Redirect)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()

    original = fetcher._ensure_public_host

    def allow_only_test_server(url):
        if url.startswith(f"http://127.0.0.1:{port}"):
            return  # 테스트 서버를 '공개 사이트'로 취급
        original(url)

    monkeypatch.setattr(fetcher, "_ensure_public_host", allow_only_test_server)
    try:
        with pytest.raises(ValueError, match="내부 네트워크"):
            fetcher.fetch_html(f"http://127.0.0.1:{port}/notice")
    finally:
        server.shutdown()


def test_reader_never_receives_internal_addresses():
    with pytest.raises(ValueError, match="내부 네트워크"):
        fetcher.fetch_rendered_text("http://169.254.169.254/latest/meta-data")


def test_reader_text_is_cleaned():
    raw = ("Title: 2026 테스트 해커톤\n\nURL Source: https://x.example\n\nMarkdown Content:\n"
           "![로고](https://x.example/logo.png)\n* 접수기간 2026-12-01 ~ 2026-12-20\n"
           "[접수하기](https://x.example/apply)\n---\n* 접수기간 2026-12-01 ~ 2026-12-20\n")
    title, body = fetcher._clean_reader_text(raw)
    assert title == "2026 테스트 해커톤"
    assert "logo.png" not in body                       # 이미지 표시는 지움
    assert "접수하기: https://x.example/apply" in body    # 링크는 '글자: 주소'로 살림
    assert body.count("접수기간") == 2 and "---" not in body
