"""storage.py: SQLite 저장 (테스트마다 임시 데이터베이스 파일 사용)."""
import pytest

import storage

ALICE = "11111111-aaaa-4bbb-8ccc-000000000001"
BOB = "22222222-aaaa-4bbb-8ccc-000000000002"


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTO_SPEC_DB", str(tmp_path / "test.db"))
    monkeypatch.delenv("TURSO_DATABASE_URL", raising=False)  # 내 PC 설정과 상관없이 파일 저장으로 시험
    monkeypatch.delenv("TURSO_AUTH_TOKEN", raising=False)


def record(i, name, **extra):
    return {"id": i, "url": f"https://contest.example/{i}", "title": name, "saved_at": "2026-12-07T10:00",
            "status": "관심", "info": {"competition_name": name, "deadline": "2027-01-10"}, **extra}


def test_save_and_load_keep_order_and_fields():
    records = [record("b", "공모전 B", status="지원 예정"), record("a", "공모전 A", example=True, source="위비티")]
    storage.replace_records(ALICE, records)
    loaded = storage.load_records(ALICE)
    assert [r["id"] for r in loaded] == ["b", "a"]           # 저장 순서 유지
    assert loaded[0]["status"] == "지원 예정"
    assert loaded[1]["example"] is True and loaded[1]["source"] == "위비티"
    assert loaded[0]["info"]["competition_name"] == "공모전 B"  # 한글 JSON 그대로


def test_each_visitor_has_own_list():
    storage.replace_records(ALICE, [record("a", "앨리스 공고")])
    storage.replace_records(BOB, [record("b", "밥 공고")])
    assert [r["id"] for r in storage.load_records(ALICE)] == ["a"]
    assert [r["id"] for r in storage.load_records(BOB)] == ["b"]


def test_replace_handles_delete_and_edit():
    storage.replace_records(ALICE, [record("a", "A"), record("b", "B")])
    storage.replace_records(ALICE, [record("b", "B 수정됨")])   # a 삭제, b 수정
    loaded = storage.load_records(ALICE)
    assert [r["info"]["competition_name"] for r in loaded] == ["B 수정됨"]
    assert len(loaded) == 1


@pytest.mark.parametrize("bad", ["", None, "짧음", "x" * 100, "a' OR '1'='1"])
def test_invalid_visitor_ids_are_ignored(bad):
    storage.replace_records(bad, [record("a", "A")])
    assert storage.load_records(bad) == []


# ── 계정 ────────────────────────────────────────────────
def test_signup_login_and_password_is_not_stored_plain():
    storage.create_account("soyeon_01", "correct-horse-1")
    assert storage.verify_login("soyeon_01", "correct-horse-1")
    assert storage.verify_login("SOYEON_01 ", "correct-horse-1")  # 대소문자·공백 정리
    assert not storage.verify_login("soyeon_01", "wrong-password")
    assert not storage.verify_login("nobody", "correct-horse-1")
    import sqlite3
    raw = open(storage.db_path(), "rb").read() + b"".join(
        str(r).encode() for r in sqlite3.connect(storage.db_path()).execute("SELECT * FROM accounts"))
    assert b"correct-horse-1" not in raw  # 비밀번호 원문은 어디에도 없음


@pytest.mark.parametrize("username,password,msg", [
    ("ab", "longenough1", "아이디"), ("Bad Name", "longenough1", "아이디"), ("good_name", "short", "8자"),
])
def test_signup_rejects_bad_input(username, password, msg):
    with pytest.raises(storage.AccountError, match=msg):
        storage.create_account(username, password)


def test_duplicate_username_is_rejected():
    storage.create_account("same_id", "password-123")
    with pytest.raises(storage.AccountError, match="이미 있는"):
        storage.create_account("same_id", "password-456")


def test_session_token_keeps_login_and_ends_on_logout():
    storage.create_account("keeper", "password-123")
    token = storage.create_session("keeper")
    assert storage.user_from_session(token) == "keeper"
    assert storage.user_from_session("made-up-token") is None
    storage.end_session(token)
    assert storage.user_from_session(token) is None


def test_session_without_keep_logs_out_after_idle(monkeypatch):
    """'로그인 유지'를 안 고르면 30분 쉬면 끊기고, 쓰는 동안은 계속 유지 (12-12)."""
    from datetime import datetime, timedelta, timezone
    storage.create_account("public_pc", "password-123")
    clock = {"now": datetime(2026, 12, 12, 9, 0, tzinfo=timezone.utc)}
    monkeypatch.setattr(storage, "_now", lambda: clock["now"])
    short = storage.create_session("public_pc", keep=False)
    kept = storage.create_session("public_pc", keep=True)
    assert storage.session_info(short) == ("public_pc", False)
    # 20분마다 누르면 계속 로그인 상태 (마지막 사용 시각이 갱신됨)
    for _ in range(4):
        clock["now"] += timedelta(minutes=20)
        assert storage.session_info(short, touch=True) == ("public_pc", False)
    # 31분 쉬면 끊김. 로그인 유지를 고른 토큰은 그대로
    clock["now"] += timedelta(minutes=storage.IDLE_MINUTES + 1)
    assert storage.session_info(short, touch=True) is None
    assert storage.user_from_session(short) is None  # 지워져서 다시 써도 안 됨
    assert storage.session_info(kept, touch=True) == ("public_pc", True)


def test_short_session_has_hard_limit_and_old_sessions_keep_login(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone
    storage.create_account("busy", "password-123")
    clock = {"now": datetime(2026, 12, 12, 9, 0, tzinfo=timezone.utc)}
    monkeypatch.setattr(storage, "_now", lambda: clock["now"])
    token = storage.create_session("busy", keep=False)
    for _ in range(storage.SHORT_SESSION_HOURS * 3 + 1):  # 12시간 넘게 계속 써도
        clock["now"] += timedelta(minutes=20)
        storage.session_info(token, touch=True)
    assert storage.session_info(token) is None  # 12시간이 지나면 다시 로그인

    # 자동 로그아웃 전에 만든 데이터베이스: 칸을 더하고 예전 로그인은 '로그인 유지'로
    import sqlite3
    old = tmp_path / "old.db"
    conn = sqlite3.connect(old)
    conn.execute("CREATE TABLE sessions (token_hash TEXT PRIMARY KEY, username TEXT NOT NULL, expires_at TEXT NOT NULL)")
    conn.execute("INSERT INTO sessions VALUES (?, 'busy', '2099-01-01T00:00:00+00:00')", (storage._token_hash("old-token"),))
    conn.commit(); conn.close()
    monkeypatch.setenv("AUTO_SPEC_DB", str(old))
    assert storage.session_info("old-token") == ("busy", True)


def test_password_change_logs_out_other_devices():
    storage.create_account("mover", "password-123")
    other_device = storage.create_session("mover")
    with pytest.raises(storage.AccountError, match="현재 비밀번호"):
        storage.change_password("mover", "wrong", "new-password-1")
    storage.change_password("mover", "password-123", "new-password-1")
    assert storage.user_from_session(other_device) is None
    assert storage.verify_login("mover", "new-password-1")


def test_delete_account_removes_records_and_sessions():
    storage.create_account("leaver", "password-123")
    owner = storage.account_owner("leaver")
    storage.replace_records(owner, [record("a", "A")])
    token = storage.create_session("leaver")
    storage.delete_account("leaver")
    assert storage.load_records(owner) == []
    assert storage.user_from_session(token) is None
    assert not storage.verify_login("leaver", "password-123")


def test_turso_path_uses_libsql(tmp_path, monkeypatch):
    """Turso 설정이 있으면 libsql로 연결 — 실제 서버 대신 로컬 파일로 같은 코드 경로를 시험."""
    pytest.importorskip("libsql")
    monkeypatch.setattr(storage, "_turso_settings", lambda: (str(tmp_path / "turso.db"), "test-token"))
    assert storage.is_persistent()
    storage.replace_records(ALICE, [record("a", "A"), record("b", "B")])
    assert [r["id"] for r in storage.load_records(ALICE)] == ["a", "b"]
    storage.create_account("tursouser", "password-123")
    with pytest.raises(storage.AccountError):
        storage.create_account("tursouser", "password-456")   # libsql은 중복을 ValueError로 알려 줌
    assert storage.verify_login("tursouser", "password-123")


def test_without_turso_is_not_persistent():
    assert not storage.is_persistent()


def test_browser_id_cannot_pretend_to_be_an_account():
    """브라우저 값을 'acct-아이디'로 바꿔 남의 계정 목록을 여는 공격 차단 (교수 평가에서 지적)."""
    assert storage.valid_guest_id(ALICE)
    assert storage.valid_guest_id("0123456789abcdef0123456789abcdef")
    for fake in ["acct-tursouser", "acct-abcdefghijklmn", "ACCT-ABCDEFGHIJKLMNOP", "../../etc", "", None, 123]:
        assert not storage.valid_guest_id(fake)


def test_login_failures_are_counted_on_server():
    storage.create_account("lockuser", "password-123")
    for _ in range(storage.LOGIN_FAIL_LIMIT):
        assert not storage.login_locked("lockuser")
        storage.record_login_failure("LockUser ")   # 대소문자·공백이 달라도 같은 아이디로 셈
    assert storage.login_locked("lockuser")
    assert not storage.login_locked("otheruser")
    storage.clear_login_failures("lockuser")
    assert not storage.login_locked("lockuser")


def test_memo_is_saved_and_old_database_gets_memo_column(tmp_path, monkeypatch):
    """교안 5교시: 공고마다 메모를 남기고 다시 열어도 남아 있어야 함. 메모 칸이 없던 옛 데이터베이스도 그대로 열려야 함."""
    import sqlite3
    old = tmp_path / "old.db"
    conn = sqlite3.connect(old)
    conn.execute("CREATE TABLE records (user_id TEXT NOT NULL, id TEXT NOT NULL, position INTEGER NOT NULL, "
                 "url TEXT NOT NULL DEFAULT '', title TEXT NOT NULL DEFAULT '', saved_at TEXT, "
                 "status TEXT NOT NULL DEFAULT '관심', example INTEGER NOT NULL DEFAULT 0, "
                 "source TEXT NOT NULL DEFAULT '', info TEXT NOT NULL, PRIMARY KEY (user_id, id))")
    conn.execute("INSERT INTO records (user_id, id, position, info) VALUES (?, 'a', 0, '{}')", (ALICE,))
    conn.commit()
    conn.close()
    monkeypatch.setattr(storage, "db_path", lambda: old)
    monkeypatch.delenv("TURSO_DATABASE_URL", raising=False)
    assert storage.load_records(ALICE)[0]["id"] == "a"          # 옛 기록이 그대로 열림
    storage.replace_records(ALICE, [{"id": "a", "info": {}, "memo": "팀원 2명 구하기"}])
    assert storage.load_records(ALICE)[0]["memo"] == "팀원 2명 구하기"


def test_checked_documents_are_saved_and_cleaned():
    storage.replace_records(ALICE, [record("a", "공모전 A", docs_done=["참가신청서", "", 3, "기획서", "참가신청서"])])
    assert storage.load_records(ALICE)[0]["docs_done"] == ["참가신청서", "기획서"]  # 빈 값·숫자·중복은 버림
    storage.replace_records(ALICE, [record("a", "공모전 A")])
    assert "docs_done" not in storage.load_records(ALICE)[0]


def test_old_database_without_docs_column_gets_it(tmp_path, monkeypatch):
    """12-11 이전 데이터베이스(서류 칸 없음)도 그대로 열리고 칸이 더해짐."""
    import sqlite3
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE records (user_id TEXT NOT NULL, id TEXT NOT NULL, position INTEGER NOT NULL, "
                 "url TEXT NOT NULL DEFAULT '', title TEXT NOT NULL DEFAULT '', saved_at TEXT, "
                 "status TEXT NOT NULL DEFAULT '관심', example INTEGER NOT NULL DEFAULT 0, "
                 "source TEXT NOT NULL DEFAULT '', info TEXT NOT NULL, memo TEXT NOT NULL DEFAULT '', "
                 "PRIMARY KEY (user_id, id))")
    conn.execute("INSERT INTO records (user_id, id, position, info) VALUES (?, 'a', 0, '{}')", (ALICE,))
    conn.commit()
    conn.close()
    monkeypatch.setenv("AUTO_SPEC_DB", str(path))
    assert [r["id"] for r in storage.load_records(ALICE)] == ["a"]


def test_share_link_keeps_only_notice_content_and_expires():
    rec = record("a", "공모전 A", memo="내 비밀 메모", docs_done=["기획서"], status="지원 예정")
    code = storage.create_share(rec)
    shared = storage.load_share(code)
    assert shared["info"]["competition_name"] == "공모전 A"
    assert set(shared) == {"url", "title", "info"}  # 메모·서류 체크·진행 상태는 보내지 않음
    assert storage.load_share("없는코드") is None and storage.load_share("A" * 12) is None
    assert storage.load_share("x' OR '1'='1") is None  # 형식이 틀린 코드는 데이터베이스에 묻지도 않음

    from datetime import datetime, timedelta, timezone
    old = (datetime.now(timezone.utc) - timedelta(days=storage.SHARE_DAYS + 1)).isoformat()
    with storage._db() as conn:
        conn.execute("UPDATE shares SET created_at = ? WHERE code = ?", (old, code))
    assert storage.load_share(code) is None  # 30일 지나면 열리지 않음
