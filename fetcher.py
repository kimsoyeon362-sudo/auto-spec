"""공고 URL에 접속해 페이지 HTML을 가져옵니다."""

import ipaddress
import re
import socket
import ssl
from urllib.parse import urljoin, urlparse

import requests
import requests.adapters

# truststore가 ssl.SSLContext를 바꿔 끼우기 전의 원래 것 (중간 인증서 보완 때 직접 검사 설정을 만들 때 사용)
_PLAIN_SSL_CONTEXT = ssl.SSLContext

# 중간 인증서를 빠뜨린 사이트(국내 사이트에 흔함)는 브라우저에서는 열리지만 requests에서는
# SSL 오류가 납니다. truststore를 쓰면 Windows·macOS 인증서 저장소로 검사해서
# 브라우저와 같은 결과가 나옵니다. (pip install truststore, Python 3.10 이상)
# 리눅스(Streamlit Cloud)에서는 아래 _context_with_missing_intermediate가 같은 일을 합니다.
try:
    import truststore
    truststore.inject_into_ssl()
except ImportError:
    truststore = None


# "Mozilla/5.0"만 보내면 봇으로 보고 막는 사이트가 많아 실제 브라우저 값에 가깝게 보냅니다.
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8",
}
MAX_BYTES = 5 * 1024 * 1024  # 5MB 넘는 페이지는 공고가 아닐 가능성이 큼
META_CHARSET = re.compile(rb"""<meta[^>]+charset\s*=\s*["']?\s*([\w\-]+)""", re.IGNORECASE)


def normalize_url(url: str) -> str:
    """앞뒤 공백을 지우고, www.example.com처럼 입력하면 https://를 붙입니다."""
    url = url.strip()
    if url and "://" not in url:
        url = "https://" + url
    return url


def _decode(response: requests.Response) -> str:
    """한글이 깨지지 않도록 HTML 안의 charset을 먼저 보고 인코딩을 정합니다."""
    content = response.content
    header_has_charset = "charset" in response.headers.get("Content-Type", "").lower()

    encoding = response.encoding if header_has_charset else None
    if not encoding:
        match = META_CHARSET.search(content[:4096])
        if match:
            encoding = match.group(1).decode("ascii", "ignore")
    if not encoding:
        encoding = response.apparent_encoding or "utf-8"

    # EUC-KR 페이지에 cp949 전용 글자가 섞여 깨지는 경우가 많아 cp949로 읽습니다.
    if encoding.lower().replace("_", "-") in ("euc-kr", "ks-c-5601-1987", "ksc5601"):
        encoding = "cp949"

    try:
        return content.decode(encoding, errors="replace")
    except LookupError:
        return content.decode("utf-8", errors="replace")


MAX_REDIRECTS = 5


def _ensure_public_host(url: str) -> None:
    """서버 내부 주소(localhost, 사설 IP, 클라우드 메타데이터 등)에는 접속하지 않습니다.

    공개 웹앱이라 누구나 URL을 넣을 수 있으므로, 서버 안쪽 서비스를 대신 열어 주는 통로가
    되지 않도록 공개 인터넷 주소만 허용합니다. 리다이렉트로 넘어가는 주소도 매번 확인합니다.
    """
    parsed = urlparse(url)
    host = parsed.hostname
    if parsed.scheme not in ("http", "https") or not host:
        raise ValueError("http:// 또는 https://로 시작하는 올바른 URL을 입력해 주세요.")

    try:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        addresses = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except ValueError as error:  # 포트 번호가 잘못된 경우
        raise ValueError("URL의 포트 번호가 올바르지 않아요.") from error
    except (socket.gaierror, UnicodeError) as error:
        raise RuntimeError("사이트 주소를 찾지 못했어요. URL을 확인해 주세요.") from error

    for address in addresses:
        ip = ipaddress.ip_address(address[4][0].split("%")[0])
        mapped = getattr(ip, "ipv4_mapped", None)  # ::ffff:127.0.0.1 같은 형태
        if not ip.is_global or (mapped is not None and not mapped.is_global):
            raise ValueError("내부 네트워크 주소는 분석할 수 없어요. 공개된 공고 페이지 주소를 입력해 주세요.")


def _request(session: requests.Session, url: str, **kwargs) -> requests.Response:
    """리다이렉트를 직접 따라가며 각 주소가 공개 주소인지 확인합니다."""
    for _ in range(MAX_REDIRECTS + 1):
        _ensure_public_host(url)
        response = session.get(url, timeout=15, allow_redirects=False, **kwargs)
        if not response.is_redirect:
            return response
        url = urljoin(url, response.headers.get("Location", ""))
        response.close()
    raise RuntimeError("페이지가 다른 주소로 너무 여러 번 넘어가요. 공고 상세 페이지 주소를 확인해 주세요.")


# ── 중간 인증서를 빠뜨린 사이트 보완 (보안 검사는 그대로) ─────────
# 서버가 중간 인증서를 안 보내면 리눅스(Streamlit Cloud)에서는 SSL 오류가 납니다. 브라우저처럼
# 사이트 인증서에 적힌 '발급자 인증서 주소(AIA)'에서 중간 인증서를 받아 와 다시 검사합니다.
# 검사를 끄는 게 아니라 빠진 조각을 채우는 것이라, 가짜 인증서는 여전히 걸러집니다.
_INTERMEDIATE_CONTEXTS: dict[str, ssl.SSLContext] = {}
MAX_CERT_BYTES = 64 * 1024


class _ContextAdapter(requests.adapters.HTTPAdapter):
    def __init__(self, context: ssl.SSLContext):
        self._context = context
        super().__init__()

    def init_poolmanager(self, *args, **kwargs):
        kwargs["ssl_context"] = self._context
        return super().init_poolmanager(*args, **kwargs)


def _ca_issuer_url(cert) -> str:
    from cryptography import x509
    from cryptography.x509.oid import AuthorityInformationAccessOID
    try:
        aia = cert.extensions.get_extension_for_class(x509.AuthorityInformationAccess).value
    except x509.ExtensionNotFound:
        return ""
    for item in aia:
        location = getattr(item.access_location, "value", "")
        if item.access_method == AuthorityInformationAccessOID.CA_ISSUERS and str(location).startswith("http"):
            return str(location)
    return ""


def _context_with_missing_intermediate(url: str) -> ssl.SSLContext | None:
    """빠진 중간 인증서를 받아 넣은 검사용 SSL 설정을 만듭니다. 못 만들면 None."""
    parsed = urlparse(url)
    host, port = parsed.hostname, parsed.port or 443
    if parsed.scheme != "https" or not host:
        return None
    if host in _INTERMEDIATE_CONTEXTS:
        return _INTERMEDIATE_CONTEXTS[host]
    try:
        import certifi
        from cryptography import x509
        from cryptography.hazmat.primitives.serialization import Encoding
    except ImportError:
        return None

    try:
        _ensure_public_host(url)
        # 1) 사이트 인증서만 받아 오기 (여기서는 검사하지 않음 — 아래 3)에서 제대로 검사)
        peek = _PLAIN_SSL_CONTEXT(ssl.PROTOCOL_TLS_CLIENT)
        peek.check_hostname = False
        peek.verify_mode = ssl.CERT_NONE
        with socket.create_connection((host, port), timeout=10) as raw, \
                peek.wrap_socket(raw, server_hostname=host) as tls:
            cert = x509.load_der_x509_certificate(tls.getpeercert(binary_form=True))

        # 2) 인증서에 적힌 주소에서 중간 인증서 받기 (최대 2단계)
        pems = []
        for _ in range(2):
            issuer_url = _ca_issuer_url(cert)
            if not issuer_url:
                break
            _ensure_public_host(issuer_url)
            response = requests.get(issuer_url, timeout=10, headers=HEADERS, allow_redirects=False)
            data = response.content
            if response.status_code != 200 or not data or len(data) > MAX_CERT_BYTES:
                break
            if data.lstrip().startswith(b"-----BEGIN"):
                cert = x509.load_pem_x509_certificate(data)
            else:
                cert = x509.load_der_x509_certificate(data)
            pems.append(cert.public_bytes(Encoding.PEM).decode("ascii"))
            if cert.issuer == cert.subject:
                break
        if not pems:
            return None

        # 3) 공인 루트 인증서 목록(certifi) + 받은 중간 인증서로 '정상 검사'하는 설정
        context = _PLAIN_SSL_CONTEXT(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = True
        context.verify_mode = ssl.CERT_REQUIRED
        context.load_verify_locations(cafile=certifi.where())
        context.load_verify_locations(cadata="\n".join(pems))
    except (OSError, ValueError, RuntimeError, requests.exceptions.RequestException):
        return None

    _INTERMEDIATE_CONTEXTS[host] = context
    return context


def _get(url: str, context: ssl.SSLContext | None = None) -> requests.Response:
    """브라우저처럼 요청합니다. 403이면 첫 화면을 먼저 열어 쿠키를 받은 뒤 한 번 더 시도합니다."""
    parsed = urlparse(url)
    home = f"{parsed.scheme}://{parsed.netloc}/"
    with requests.Session() as session:
        session.headers.update(HEADERS)
        if context is not None:
            session.mount("https://", _ContextAdapter(context))
        response = _request(session, url, headers={"Referer": home})
        if response.status_code == 403:
            _request(session, home)
            response = _request(session, url, headers={"Referer": home})
        return response


def fetch_html(url: str) -> str:
    """URL에 접속해 페이지 HTML을 반환한다."""
    url = normalize_url(url)
    parsed_url = urlparse(url)

    if parsed_url.scheme not in ("http", "https") or not parsed_url.netloc:
        raise ValueError("http:// 또는 https://로 시작하는 올바른 URL을 입력해 주세요.")

    try:
        try:
            response = _get(url)
        except requests.exceptions.SSLError:
            # 중간 인증서가 빠진 사이트면 채워서 한 번 더 (못 채우면 원래 SSL 오류 안내)
            context = _context_with_missing_intermediate(url)
            if context is None:
                raise
            response = _get(url, context)
        response.raise_for_status()

    except requests.exceptions.Timeout as error:
        raise RuntimeError("페이지 접속 시간이 초과됐어요. 잠시 후 다시 시도해 주세요.") from error

    except requests.exceptions.HTTPError as error:
        # Response는 4xx/5xx일 때 False로 평가되므로 반드시 'is not None'으로 확인합니다.
        status_code = error.response.status_code if error.response is not None else "알 수 없음"
        hint = {
            403: "사이트가 자동 접속을 막고 있어요.",
            404: "페이지를 찾을 수 없어요. 주소를 확인해 주세요.",
            429: "요청이 너무 많아요. 잠시 후 다시 시도해 주세요.",
        }.get(status_code, "")
        raise RuntimeError(f"페이지 요청에 실패했어요 (상태 코드 {status_code}). {hint}".strip()) from error

    except requests.exceptions.SSLError as error:
        # 이 문구는 웹 사이트 방문자에게도 보이므로 방문자가 할 수 없는 설치 안내는 넣지 않습니다.
        # (truststore가 없으면 requirements.txt로 설치되지 않은 것: 개발자가 pip install -r requirements.txt)
        hint = "사이트의 인증서 설정에 문제가 있어 안전하게 접속할 수 없어요. 다른 공고 사이트의 주소로 시도해 주세요."
        raise RuntimeError(f"사이트의 보안 인증서를 확인하지 못했어요. {hint}") from error

    except requests.exceptions.RequestException as error:
        raise RuntimeError("페이지에 접속하지 못했어요. URL과 인터넷 연결을 확인해 주세요.") from error

    content_type = response.headers.get("Content-Type", "").lower()
    if content_type and "html" not in content_type and "xml" not in content_type:
        kind = "PDF 파일" if "pdf" in content_type else "웹 페이지가 아닌 파일"
        raise RuntimeError(f"입력한 주소는 {kind}이에요. 공고 페이지 주소를 입력해 주세요.")

    if len(response.content) > MAX_BYTES:
        raise RuntimeError("페이지가 너무 커서 분석할 수 없어요.")

    return _decode(response)


# ── 포스터 이미지 (글 없이 이미지로만 올라온 공고용) ─────────────
IMAGE_TYPES = {"image/png", "image/jpeg", "image/webp", "image/gif"}  # OpenAI가 읽을 수 있는 형식
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MIN_IMAGE_BYTES = 15 * 1024  # 아이콘·로고·여백 이미지는 건너뜀


def fetch_image(url: str, referer: str = "") -> tuple[str, bytes] | None:
    """이미지를 내려받아 (MIME 형식, 바이트)를 반환합니다. 쓸 수 없는 이미지면 None.

    공고 페이지가 가리키는 주소라 내부 주소 차단(_request)을 똑같이 거치고,
    크기 제한을 넘으면 받는 도중에 멈춥니다.
    """
    try:
        with requests.Session() as session:
            session.headers.update(HEADERS)
            headers = {"Accept": "image/avif,image/webp,image/png,image/*;q=0.8"}
            if referer:
                headers["Referer"] = referer  # 다른 사이트에서 이미지 가져가기를 막는 곳이 많음
            response = _request(session, url, headers=headers, stream=True)
            with response:
                if response.status_code != 200:
                    return None
                mime = response.headers.get("Content-Type", "").split(";")[0].strip().lower()
                if mime == "image/jpg":
                    mime = "image/jpeg"
                if mime not in IMAGE_TYPES:
                    return None
                data = bytearray()
                for chunk in response.iter_content(64 * 1024):
                    data.extend(chunk)
                    if len(data) > MAX_IMAGE_BYTES:
                        return None
    except (ValueError, RuntimeError, requests.exceptions.RequestException):
        return None
    if len(data) < MIN_IMAGE_BYTES:
        return None
    return mime, bytes(data)


# ── 화면을 그린 뒤 글을 불러오는 사이트 (씽굿·데이콘 등) ─────────
# 이 앱은 자바스크립트를 실행하지 않아 이런 사이트에서는 빈 틀만 받습니다. 그때만 외부 읽기 서비스
# Jina Reader(r.jina.ai)가 진짜 브라우저로 페이지를 열어 다 그려진 글을 돌려주게 합니다.
# - 공개 공고 주소만 전달됩니다(내부 주소는 아래에서 먼저 막음). 10초 안팎 걸립니다.
# - 무료는 분당 약 20회. Secrets/.env에 JINA_API_KEY를 넣으면 한도가 늘어납니다(선택).
READER_URL = "https://r.jina.ai/"
READER_TIMEOUT = 45
MAX_READER_CHARS = 200_000
_MD_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_MD_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_MD_SCRIPT_LINK = re.compile(r"\[[^\]]*\]\((?:javascript:[^)]*|#[^)]*)\)\)?")


def _clean_reader_text(text: str) -> tuple[str, str]:
    """읽기 서비스가 돌려준 마크다운에서 (제목, 본문)을 꺼냅니다.
    이미지 표시는 지우고, [글자](주소) 링크는 '글자: 주소'로 바꿔 접수·첨부 링크를 살립니다."""
    title = ""
    match = re.search(r"^Title:\s*(.+)$", text, re.MULTILINE)
    if match:
        title = match.group(1).strip()
    marker = text.find("Markdown Content:")
    body = text[marker + len("Markdown Content:"):] if marker >= 0 else text
    body = _MD_IMAGE.sub("", body)
    body = _MD_SCRIPT_LINK.sub("", body)  # [기타](javascript:void(0)) 같은 메뉴·필터 버튼은 버림
    body = _MD_LINK.sub(lambda m: f"{m.group(1).strip()}: {m.group(2)}", body)
    lines = []
    for line in body.splitlines():
        line = line.strip().strip("*#>|-").strip()
        if line and not re.fullmatch(r"[\W_]+", line) and (not lines or lines[-1] != line):
            lines.append(line)
    return title, "\n".join(lines)


def fetch_rendered_text(url: str) -> tuple[str, str]:
    """자바스크립트로 그려지는 페이지를 외부 읽기 서비스로 읽어 (제목, 본문)을 돌려줍니다."""
    import os

    url = normalize_url(url)
    _ensure_public_host(url)  # 외부 서비스에도 내부 주소는 넘기지 않음
    headers = {"Accept": "text/plain", "X-Timeout": "30", "User-Agent": "auto-spec"}
    if os.getenv("JINA_API_KEY"):
        headers["Authorization"] = f"Bearer {os.getenv('JINA_API_KEY')}"
    try:
        response = requests.get(READER_URL + url, headers=headers, timeout=READER_TIMEOUT)
    except requests.exceptions.Timeout as error:
        raise RuntimeError("이 사이트는 읽는 데 시간이 너무 오래 걸려요. 공고 글을 복사해 입력칸에 붙여 넣어 주세요.") from error
    except requests.exceptions.RequestException as error:
        raise RuntimeError("이 사이트를 읽는 도우미 서비스에 접속하지 못했어요. 공고 글을 복사해 붙여 넣어 주세요.") from error
    if response.status_code == 429:
        raise RuntimeError("지금 이 사이트 읽기 요청이 많아요. 1분 뒤 다시 시도하거나 공고 글을 붙여 넣어 주세요.")
    if response.status_code != 200:
        raise RuntimeError(f"이 사이트를 읽지 못했어요 (상태 코드 {response.status_code}). 공고 글을 붙여 넣어 주세요.")
    return _clean_reader_text(response.text[:MAX_READER_CHARS])
