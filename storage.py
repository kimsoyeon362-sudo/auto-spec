"""저장한 공고와 계정을 SQLite 데이터베이스에 보관합니다.

- 저장 위치 두 가지 (같은 SQLite 문법·같은 테이블):
  1) Turso(SQLite 클라우드): 환경 변수 TURSO_DATABASE_URL과 TURSO_AUTH_TOKEN이 있으면 사용.
     서버 밖에 있어서 Streamlit Cloud가 다시 시작돼도 계정·공고가 남습니다(배포용).
  2) 로컬 SQLite 파일: 위 값이 없으면 data/auto_spec.db (AUTO_SPEC_DB로 변경 가능, .gitignore). 개발·테스트용.
- 방문자(브라우저)마다 무작위 식별 번호(user_id)를 두고, 그 번호별로 따로 저장합니다.
  웹사이트는 여러 사람이 파일 하나를 함께 쓰므로, 서로의 목록이 섞이지 않게 하기 위해서입니다.
- Streamlit Cloud는 서버가 다시 시작되면 파일이 지워집니다. 그래서 app.py는 브라우저에도 백업을 두고,
  데이터베이스가 비어 있으면 백업에서 되살립니다(sync_browser_storage).
- 계정(선택): accounts(아이디·비밀번호 해시)와 sessions(로그인 유지 토큰의 해시) 테이블.
  로그인하면 공고 목록 주인이 브라우저 번호 대신 'acct-아이디'가 되어 여러 기기에서 같은 목록을 봅니다.
  비밀번호는 scrypt 해시(+무작위 소금)로만, 로그인 토큰은 SHA-256 해시로만 저장합니다.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parent / "data" / "auto_spec.db"
USER_ID_PATTERN = re.compile(r"[A-Za-z0-9-]{16,64}|acct-[a-z0-9_]{4,20}")  # 브라우저 번호 또는 계정
# 브라우저가 보내는 번호는 무작위 UUID(또는 16진수 32자리)만 인정. 'acct-'로 시작하는 계정 번호를
# 브라우저 값으로 흉내 내면 남의 목록을 읽고 덮어쓸 수 있으므로 반드시 이 형식으로 따로 검사함
GUEST_ID_PATTERN = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{32}")
LOGIN_FAIL_LIMIT = 10           # 아이디 하나당
LOGIN_FAIL_WINDOW = timedelta(minutes=15)  # 이 시간 안에 이만큼 틀리면 잠시 잠금 (새로고침해도 유지)
USERNAME_PATTERN = re.compile(r"[a-z0-9_]{4,20}")  # 아이디: 영문 소문자·숫자·밑줄 4~20자
MIN_PASSWORD = 8
SESSION_DAYS = 30               # '로그인 유지'를 고른 경우
IDLE_MINUTES = 30               # '로그인 유지'를 안 고르면 이 시간 동안 아무것도 안 누를 때 자동 로그아웃 (12-12)
SHORT_SESSION_HOURS = 12        # '로그인 유지'를 안 고른 로그인의 최대 길이 (계속 써도 이만큼 지나면 다시 로그인)
TOUCH_EVERY = timedelta(minutes=1)  # 마지막 사용 시각은 1분에 한 번만 기록 (누를 때마다 DB에 쓰지 않게)
MEMO_MAX = 1000  # 메모 최대 글자 수
_lock = threading.Lock()  # Streamlit은 방문자마다 다른 스레드에서 돌아서 쓰기를 한 줄로 세움

SCHEMA = """
CREATE TABLE IF NOT EXISTS records (
    user_id   TEXT NOT NULL,              -- 방문자(브라우저) 식별 번호
    id        TEXT NOT NULL,              -- 공고 기록 번호
    position  INTEGER NOT NULL,           -- 저장한 순서(목록 순서 유지용)
    url       TEXT NOT NULL DEFAULT '',   -- 공고 원문 주소
    title     TEXT NOT NULL DEFAULT '',   -- 페이지 제목
    saved_at  TEXT,                       -- 저장 시각
    status    TEXT NOT NULL DEFAULT '관심', -- 진행 상태: 관심 / 지원 예정 / 지원 완료
    example   INTEGER NOT NULL DEFAULT 0, -- 예시 공고 여부
    source    TEXT NOT NULL DEFAULT '',   -- 예시 공고를 가져온 사이트
    info      TEXT NOT NULL,              -- AI가 정리한 항목(JSON)
    memo      TEXT NOT NULL DEFAULT '',   -- 사용자가 남긴 메모 (예: 팀원 구함, 포트폴리오 준비)
    docs_done TEXT NOT NULL DEFAULT '[]', -- 준비를 마친 제출 서류 이름 목록(JSON)
    PRIMARY KEY (user_id, id)
);
CREATE INDEX IF NOT EXISTS idx_records_user ON records (user_id, position);
CREATE TABLE IF NOT EXISTS accounts (
    username   TEXT PRIMARY KEY,           -- 아이디
    pw_hash    TEXT NOT NULL,              -- scrypt 해시 (원래 비밀번호는 저장하지 않음)
    salt       TEXT NOT NULL,              -- 사람마다 다른 무작위 값
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,           -- 로그인 유지 토큰의 SHA-256 (토큰 원본은 브라우저에만)
    username   TEXT NOT NULL REFERENCES accounts(username) ON DELETE CASCADE,
    expires_at TEXT NOT NULL,
    keep       INTEGER NOT NULL DEFAULT 1, -- 1 = 로그인 유지(30일), 0 = 30분 쉬면 자동 로그아웃
    last_seen  TEXT                        -- 마지막으로 화면을 누른 시각 (UTC)
);
CREATE TABLE IF NOT EXISTS login_failures (
    username  TEXT NOT NULL,               -- 로그인에 실패한 아이디
    failed_at TEXT NOT NULL                -- 실패 시각 (UTC)
);
CREATE INDEX IF NOT EXISTS idx_login_failures ON login_failures (username, failed_at);
CREATE TABLE IF NOT EXISTS shares (
    code       TEXT PRIMARY KEY,           -- 공유 링크의 무작위 코드 (?share=코드)
    record     TEXT NOT NULL,              -- 공유한 공고(JSON). 메모·진행 상태 같은 내 정보는 빼고 저장
    created_at TEXT NOT NULL               -- 만든 시각 (UTC). SHARE_DAYS가 지나면 지움
);
"""


def db_path() -> Path:
    return Path(os.getenv("AUTO_SPEC_DB") or DEFAULT_DB)


def _turso_settings() -> tuple[str, str] | None:
    url, token = os.getenv("TURSO_DATABASE_URL", "").strip(), os.getenv("TURSO_AUTH_TOKEN", "").strip()
    return (url, token) if url and token else None


def is_persistent() -> bool:
    """서버가 다시 시작돼도 남는 저장소(Turso)를 쓰는지. 아니면 화면에 '시범 운영' 안내를 띄움."""
    return _turso_settings() is not None


_schema_ready: set[str] = set()  # 테이블 만들기는 저장소마다 한 번만 (원격은 왕복 시간이 들어서)


def _connect():
    turso = _turso_settings()
    if turso:
        import libsql  # Turso 공식 Python 라이브러리 (sqlite3와 같은 사용법)
        conn = libsql.connect(database=turso[0], auth_token=turso[1])
        target = turso[0]
    else:
        path = db_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path, timeout=10)
        conn.execute("PRAGMA journal_mode=WAL")  # 읽는 사람과 쓰는 사람이 서로 기다리지 않게
        target = str(path)
    if target not in _schema_ready:
        for statement in SCHEMA.split(";"):
            if statement.strip():
                conn.execute(statement)
        # 메모 칸이 생기기 전에 만든 데이터베이스에는 칸을 더함 (기존 기록은 그대로)
        columns = [row[1] for row in conn.execute("PRAGMA table_info(records)").fetchall()]
        if "memo" not in columns:
            conn.execute("ALTER TABLE records ADD COLUMN memo TEXT NOT NULL DEFAULT ''")
        if "docs_done" not in columns:  # 12-11 제출 서류 체크리스트
            conn.execute("ALTER TABLE records ADD COLUMN docs_done TEXT NOT NULL DEFAULT '[]'")
        # 12-12 자동 로그아웃: 예전 로그인은 '로그인 유지'로 간주
        session_columns = [row[1] for row in conn.execute("PRAGMA table_info(sessions)").fetchall()]
        if "keep" not in session_columns:
            conn.execute("ALTER TABLE sessions ADD COLUMN keep INTEGER NOT NULL DEFAULT 1")
        if "last_seen" not in session_columns:
            conn.execute("ALTER TABLE sessions ADD COLUMN last_seen TEXT")
        conn.commit()
        _schema_ready.add(target)
    return conn


@contextmanager
def _db():
    """연결을 열고, 끝나면 저장(commit)·닫기. 중간에 오류가 나면 되돌림(rollback)."""
    conn = _connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        raise
    finally:
        conn.close()


def valid_user_id(user_id: str | None) -> bool:
    return bool(user_id) and bool(USER_ID_PATTERN.fullmatch(user_id))


def valid_guest_id(uid: str | None) -> bool:
    """브라우저가 보낸 식별 번호가 무작위 번호 형식인지 (계정 번호 흉내 차단)."""
    return isinstance(uid, str) and bool(GUEST_ID_PATTERN.fullmatch(uid))


DOCS_MAX = 20  # 한 공고에서 체크할 수 있는 서류 수


def _json_or_none(text):
    try:
        return json.loads(text) if text else None
    except (TypeError, ValueError):
        return None


def clean_docs_done(value) -> list[str]:
    """준비 마친 서류 목록을 글자 목록으로 정리 (파일·코드로 들어온 이상한 값은 버림)."""
    if not isinstance(value, list):
        return []
    return list(dict.fromkeys(str(v)[:100] for v in value if isinstance(v, str) and v.strip()))[:DOCS_MAX]


def load_records(user_id: str) -> list[dict]:
    """한 방문자가 저장한 공고를 저장 순서대로 돌려줍니다."""
    if not valid_user_id(user_id):
        return []
    with _lock, _db() as conn:
        rows = conn.execute(
            "SELECT id, url, title, saved_at, status, example, source, info, memo, docs_done "
            "FROM records WHERE user_id = ? ORDER BY position",
            (user_id,),
        ).fetchall()
    records = []
    for rid, url, title, saved_at, status, example, source, info, memo, docs_done in rows:
        try:
            info_dict = json.loads(info)
        except ValueError:
            continue
        record = {"id": rid, "url": url, "title": title, "saved_at": saved_at,
                  "status": status, "info": info_dict}
        if memo:
            record["memo"] = memo
        done = clean_docs_done(_json_or_none(docs_done))
        if done:
            record["docs_done"] = done
        if example:
            record.update(example=True, source=source)
        records.append(record)
    return records


def replace_records(user_id: str, records: list[dict]) -> None:
    """한 방문자의 저장 목록을 통째로 바꿉니다(저장·삭제·수정·상태 변경 모두 이 함수 하나로).
    한 번의 거래(transaction)로 처리해서 중간에 실패하면 이전 상태가 그대로 남습니다."""
    if not valid_user_id(user_id):
        return
    rows = [
        (user_id, str(r["id"]), position, r.get("url") or "", r.get("title") or "", r.get("saved_at"),
         r.get("status") or "관심", 1 if r.get("example") else 0, r.get("source") or "",
         json.dumps(r.get("info") or {}, ensure_ascii=False), (r.get("memo") or "")[:MEMO_MAX],
         json.dumps(clean_docs_done(r.get("docs_done")), ensure_ascii=False))
        for position, r in enumerate(records)
        if r.get("id")
    ]
    with _lock, _db() as conn:
        conn.execute("DELETE FROM records WHERE user_id = ?", (user_id,))
        conn.executemany(
            "INSERT OR REPLACE INTO records "
            "(user_id, id, position, url, title, saved_at, status, example, source, info, memo, docs_done) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            rows,
        )


# ── 공유 링크 ───────────────────────────────────────────
SHARE_DAYS = 30
SHARE_CODE_PATTERN = re.compile(r"[A-Za-z0-9_-]{12}")
SHARE_FIELDS = ("url", "title", "info")  # 팀원에게 보내는 것: 공고 내용만 (메모·서류 체크·진행 상태는 내 것)


def create_share(record: dict) -> str:
    """공고 하나를 공유 링크용으로 저장하고 코드를 돌려줍니다. 기한이 지난 공유는 이때 지웁니다."""
    import secrets
    code = secrets.token_urlsafe(9)  # 12자, 추측 불가
    shared = {k: record.get(k) for k in SHARE_FIELDS}
    now = datetime.now(timezone.utc)
    with _lock, _db() as conn:
        conn.execute("DELETE FROM shares WHERE created_at < ?", ((now - timedelta(days=SHARE_DAYS)).isoformat(),))
        conn.execute("INSERT INTO shares (code, record, created_at) VALUES (?, ?, ?)",
                     (code, json.dumps(shared, ensure_ascii=False), now.isoformat()))
    return code


def load_share(code: str | None) -> dict | None:
    """공유 코드로 공고를 찾습니다. 형식이 틀리거나, 없거나, 기한이 지났으면 None."""
    if not isinstance(code, str) or not SHARE_CODE_PATTERN.fullmatch(code):
        return None
    with _lock, _db() as conn:
        row = conn.execute("SELECT record, created_at FROM shares WHERE code = ?", (code,)).fetchone()
    if not row:
        return None
    if datetime.fromisoformat(row[1]) < datetime.now(timezone.utc) - timedelta(days=SHARE_DAYS):
        return None
    shared = _json_or_none(row[0])
    return shared if isinstance(shared, dict) and isinstance(shared.get("info"), dict) else None


# ── 계정 ────────────────────────────────────────────────
class AccountError(Exception):
    """화면에 그대로 보여 줄 수 있는 계정 관련 안내."""


def account_owner(username: str) -> str:
    """로그인한 사람의 공고 목록 주인 번호."""
    return f"acct-{username}"


def _hash_password(password: str, salt: bytes) -> str:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32).hex()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _check_new_password(password: str) -> None:
    if len(password) < MIN_PASSWORD:
        raise AccountError(f"비밀번호는 {MIN_PASSWORD}자 이상이어야 해요.")
    if len(password) > 128:
        raise AccountError("비밀번호가 너무 길어요 (128자까지).")


def create_account(username: str, password: str) -> None:
    username = (username or "").strip().lower()
    if not USERNAME_PATTERN.fullmatch(username):
        raise AccountError("아이디는 영문 소문자·숫자·밑줄(_)로 4~20자예요.")
    _check_new_password(password)
    salt = secrets.token_bytes(16)
    try:
        with _lock, _db() as conn:
            conn.execute("INSERT INTO accounts (username, pw_hash, salt, created_at) VALUES (?, ?, ?, ?)",
                         (username, _hash_password(password, salt), salt.hex(), _now().isoformat(timespec="seconds")))
    except (sqlite3.IntegrityError, ValueError) as error:  # Turso(libsql)는 ValueError로 알림
        if "UNIQUE" not in str(error).upper():
            raise
        raise AccountError("이미 있는 아이디예요. 다른 아이디를 써 주세요.") from error


def verify_login(username: str, password: str) -> bool:
    username = (username or "").strip().lower()
    with _lock, _db() as conn:
        row = conn.execute("SELECT pw_hash, salt FROM accounts WHERE username = ?", (username,)).fetchone()
    if not row:
        _hash_password(password or "", b"0" * 16)  # 없는 아이디도 시간이 비슷하게 걸리도록
        return False
    return hmac.compare_digest(row[0], _hash_password(password or "", bytes.fromhex(row[1])))


def login_locked(username: str) -> bool:
    """최근 15분 안에 이 아이디로 10번 넘게 틀렸는지. 접속(새로고침)과 상관없이 서버에 기록됨."""
    since = (datetime.now(timezone.utc) - LOGIN_FAIL_WINDOW).isoformat()
    with _lock, _db() as conn:
        count = conn.execute("SELECT COUNT(*) FROM login_failures WHERE username = ? AND failed_at > ?",
                             ((username or "").strip().lower(), since)).fetchone()[0]
    return count >= LOGIN_FAIL_LIMIT


def record_login_failure(username: str) -> None:
    now = datetime.now(timezone.utc)
    with _lock, _db() as conn:
        conn.execute("DELETE FROM login_failures WHERE failed_at < ?", ((now - LOGIN_FAIL_WINDOW).isoformat(),))
        conn.execute("INSERT INTO login_failures (username, failed_at) VALUES (?, ?)",
                     ((username or "").strip().lower()[:40], now.isoformat()))


def clear_login_failures(username: str) -> None:
    with _lock, _db() as conn:
        conn.execute("DELETE FROM login_failures WHERE username = ?", ((username or "").strip().lower(),))


def change_password(username: str, old_password: str, new_password: str) -> None:
    if not verify_login(username, old_password):
        raise AccountError("현재 비밀번호가 맞지 않아요.")
    _check_new_password(new_password)
    salt = secrets.token_bytes(16)
    with _lock, _db() as conn:
        conn.execute("UPDATE accounts SET pw_hash = ?, salt = ? WHERE username = ?",
                     (_hash_password(new_password, salt), salt.hex(), username))
        conn.execute("DELETE FROM sessions WHERE username = ?", (username,))  # 다른 기기 로그인도 모두 끊음


def account_info(username: str) -> dict | None:
    with _lock, _db() as conn:
        row = conn.execute("SELECT username, created_at FROM accounts WHERE username = ?", (username,)).fetchone()
    return {"username": row[0], "created_at": row[1]} if row else None


def delete_account(username: str) -> None:
    """계정과 그 계정의 공고 목록, 로그인 기록을 모두 지웁니다."""
    with _lock, _db() as conn:
        conn.execute("DELETE FROM sessions WHERE username = ?", (username,))
        conn.execute("DELETE FROM records WHERE user_id = ?", (account_owner(username),))
        conn.execute("DELETE FROM accounts WHERE username = ?", (username,))


# ── 로그인 유지 (브라우저에 토큰 원본, 데이터베이스에는 해시만) ──
def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_session(username: str, keep: bool = True) -> str:
    """로그인 토큰을 만듭니다. keep=False(공용 PC)면 IDLE_MINUTES 동안 안 쓰면 끊기고, 최대 SHORT_SESSION_HOURS."""
    token = secrets.token_urlsafe(32)
    now = _now()
    life = timedelta(days=SESSION_DAYS) if keep else timedelta(hours=SHORT_SESSION_HOURS)
    with _lock, _db() as conn:
        conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now.isoformat(timespec="seconds"),))
        conn.execute("INSERT INTO sessions (token_hash, username, expires_at, keep, last_seen) VALUES (?, ?, ?, ?, ?)",
                     (_token_hash(token), username, (now + life).isoformat(timespec="seconds"), int(keep),
                      now.isoformat(timespec="seconds")))
    return token


def session_info(token: str | None, touch: bool = False) -> tuple[str, bool] | None:
    """토큰이 살아 있으면 (아이디, 로그인 유지 여부). 만료됐거나 오래 안 썼으면 지우고 None.
    touch=True면 지금을 마지막 사용 시각으로 기록 (화면을 누를 때마다 부름)."""
    if not token or len(token) > 200:
        return None
    now = _now()
    with _lock, _db() as conn:
        row = conn.execute("SELECT username, expires_at, keep, last_seen FROM sessions WHERE token_hash = ?",
                           (_token_hash(token),)).fetchone()
        if not row:
            return None
        username, expires_at, keep, last_seen = row[0], row[1], bool(row[2]), row[3]
        idle = (not keep and last_seen
                and datetime.fromisoformat(last_seen) < now - timedelta(minutes=IDLE_MINUTES))
        if expires_at < now.isoformat(timespec="seconds") or idle:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))
            return None
        if touch and not keep and (not last_seen or datetime.fromisoformat(last_seen) < now - TOUCH_EVERY):
            conn.execute("UPDATE sessions SET last_seen = ? WHERE token_hash = ?",
                         (now.isoformat(timespec="seconds"), _token_hash(token)))
    return username, keep


def user_from_session(token: str | None) -> str | None:
    info = session_info(token)
    return info[0] if info else None


def end_session(token: str | None) -> None:
    if token:
        with _lock, _db() as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))
