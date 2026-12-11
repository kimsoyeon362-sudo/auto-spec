"""app.py 화면 흐름 (Streamlit AppTest: 브라우저 없이 app.py를 실제로 실행).

브라우저에서만 보이는 것(카드 클릭 CSS, 좁은 화면, 브라우저 저장소)은 여기서 확인할 수 없으니
Streamlit 버전을 올리거나 CSS를 고친 뒤에는 직접 화면으로도 확인하세요 (CLAUDE.md 참고).
"""
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from conftest import ROOT

APP = str(ROOT / "app.py")


def record(i: str, name: str, **info) -> dict:
    return {"id": i, "url": f"https://contest.example/{i}", "title": "", "saved_at": None,
            "info": {"competition_name": name, "deadline": "2027-01-10", **info}}


def run(target) -> AppTest:
    """AppTest나 클릭한 위젯을 실행하고, 화면에 오류가 없는지 확인합니다."""
    at = target.run()  # 위젯.run()도 AppTest를 돌려줌
    assert not at.exception, [e.value for e in at.exception]
    return at


def button(at: AppTest, label: str):
    return next(b for b in at.button if b.label == label)


def test_app_starts():
    at = run(AppTest.from_file(APP, default_timeout=60))
    # 코드에 값만 적은 줄이 Streamlit '매직'으로 화면에 찍히지 않았는지 (12-11 함수 설명 상자 3개가 보였음)
    assert not at.get("help") and not at.json, "코드 조각이 화면에 찍힘"  # st.code는 북마크 안내에 원래 있음
    assert "분석" in [b.label for b in at.button]


def test_sample_has_no_real_links_and_short_prize_summary():
    at = run(AppTest.from_file(APP, default_timeout=60))
    run(button(at, "가상 샘플 1개 보기").click())
    page = " ".join(m.value for m in at.markdown)
    assert "대상 100만원 외 2개 부문" in page
    assert "example.org" not in page
    assert "(예시)" in page


def test_clicking_cards_switches_between_notices():
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["saved"] = [record("a", "공모전 A"), record("b", "공모전 B", deadline="2027-02-01")]
    run(at)
    cards = [b for b in at.button if b.label == "열기"]
    assert len(cards) == 2
    run(cards[1].click())
    assert at.session_state["current"]["info"]["competition_name"] == "공모전 B"
    run(button(at, "← 보관함으로").click())  # 상세를 열면 카드 목록 대신 상세가 보이므로 돌아가기
    assert at.session_state["current"] is None
    run([b for b in at.button if b.label == "열기"][0].click())
    assert at.session_state["current"]["info"]["competition_name"] == "공모전 A"


def test_sidebar_menu_filters_by_status_and_status_is_saved():
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["saved"] = [record("a", "공모전 A", category="디자인"),
                                 dict(record("b", "공모전 B"), status="지원 예정")]
    run(at)
    run(next(b for b in at.button if b.label.startswith("지원 예정")).click())
    cards = [b for b in at.button if b.label == "열기"]
    assert len(cards) == 1
    run(cards[0].click())
    assert at.session_state["current"]["info"]["competition_name"] == "공모전 B"

    # 상세 화면에서 진행 상태를 '지원 완료'로 바꾸면 저장 목록에도 반영
    switch = next(w for w in at.get("button_group") if w.key == "status_b")
    run(switch.set_value("지원 완료"))
    assert next(r for r in at.session_state["saved"] if r["id"] == "b")["status"] == "지원 완료"
    # 바꾼 결과는 화면 오른쪽 위 알림으로도 잠깐 보임
    assert [t.value for t in at.toast] == ["'지원 완료'(으)로 바꿨어요."]


def test_examples_load_and_can_be_cleared():
    at = run(AppTest.from_file(APP, default_timeout=60))
    load = next(b for b in at.button if b.label.startswith("예시 공고"))
    run(load.click())
    saved = at.session_state["saved"]
    assert len(saved) >= 10 and all(r.get("example") for r in saved)
    assert len({r["source"] for r in saved}) >= 2  # 여러 사이트에서 가져옴
    page = " ".join(m.value for m in at.markdown)
    assert "예시 · " in page
    run(button(at, "예시 지우기").click())
    assert at.session_state["saved"] == []


def test_example_file_is_valid():
    import json
    data = json.loads((ROOT / "examples" / "it_contests.json").read_text(encoding="utf-8"))
    assert len(data) >= 10
    for r in data:
        assert r["url"].startswith("https://") and r["example"] is True
        assert r["info"]["competition_name"] and r["info"]["deadline"]


def test_category_is_mapped_to_fixed_list():
    from extractor import _normalize_category
    assert _normalize_category("웹/모바일/IT", "K-water AI 경진대회") == "AI, IT/개발"
    assert _normalize_category("", "공공데이터 활용 공모전") == "데이터"
    assert _normalize_category("디자인, 사진/영상") == "디자인, 사진/영상"


def test_calendar_view_shows_deadlines():
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["saved"] = [record("a", "달력 공모전", deadline="2027-01-10")]
    at.session_state["view"] = "캘린더"
    at.session_state["cal_month"] = (2027, 1)
    run(at)
    page = " ".join(m.value for m in at.markdown)
    assert "2027년 1월" in page and "달력 공모전" in page and "날짜를 누르면" in page
    assert "1월 10일 마감" not in page  # 날짜를 누르기 전엔 아래에 카드 목록이 없음


def test_calendar_day_click_shows_that_days_notices():
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["saved"] = [record("a", "열흘 공모전", deadline="2027-01-10"),
                                 record("b", "스무날 공모전", deadline="2027-01-20")]
    at.session_state["view"] = "캘린더"
    at.session_state["cal_month"] = (2027, 1)
    run(at)
    run(at.button(key="calpick_10").click())
    page = " ".join(m.value for m in at.markdown)
    assert "1월 10일 마감 1개" in page
    assert "card-name" in page and page.count("스무날 공모전") == 1  # 20일 공고는 달력 칸에만
    run(at.button(key="calpick_10").click())  # 같은 날을 다시 누르면 해제
    assert at.session_state["cal_day"] is None
    run(at.button(key="calpick_11").click())
    assert "1월 11일 마감 0개" in " ".join(m.value for m in at.markdown)


def test_bookmark_link_with_internal_address_is_refused(monkeypatch):
    # 앱은 주소보다 API 키를 먼저 확인하므로, 키가 없는 GitHub 테스트 환경에서도 주소 차단까지 가도록 가짜 키를 넣음
    # (내부 주소는 AI를 부르기 전에 막히므로 이 키는 실제로 쓰이지 않음)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-used")
    at = AppTest.from_file(APP, default_timeout=60)
    at.query_params["url"] = "공유한 글 http://127.0.0.1/notice"  # 글이 섞여도 주소만 꺼냄
    run(at)
    message, is_error = at.session_state["status"]
    assert is_error and "내부 네트워크" in message
    assert not at.query_params.get("url")  # 새로고침 때 다시 분석하지 않도록 지워짐


def test_transfer_code_moves_list_to_another_device():
    pc = AppTest.from_file(APP, default_timeout=60)
    pc.session_state["saved"] = [record("1", "공모전 하나"), record("2", "공모전 둘")]
    run(pc)
    run(button(pc, "옮기기 코드 만들기").click())
    code = pc.session_state["transfer_code"]

    phone = run(AppTest.from_file(APP, default_timeout=60))
    code_box = next(t for t in phone.text_input if t.placeholder.startswith("받은 코드"))
    code_box.input("WRONG1")
    run(button(phone, "가져오기").click())
    assert phone.session_state["status"][1] is True  # 틀린 코드는 오류

    code_box = next(t for t in phone.text_input if t.placeholder.startswith("받은 코드"))
    code_box.input(code.lower())  # 소문자로 넣어도 됨
    run(button(phone, "가져오기").click())
    assert [r["info"]["competition_name"] for r in phone.session_state["saved"]] == ["공모전 하나", "공모전 둘"]


@pytest.fixture
def app_with_import_hook():
    """불러오기(merge_imported)를 직접 부를 수 있게 app.py 복사본 끝에 시험용 코드를 붙입니다.
    components 폴더 경로 때문에 복사본은 app.py 옆에 잠깐 만들고 지웁니다."""
    copy = ROOT / "_test_app_copy.py"
    copy.write_text(
        (ROOT / "app.py").read_text(encoding="utf-8")
        + "\nif ss.get('_test_import') is not None:\n"
          "    ss['_test_result'] = merge_imported(ss.pop('_test_import'))[1]\n",
        encoding="utf-8",
    )
    yield str(copy)
    copy.unlink(missing_ok=True)


def test_broken_import_file_does_not_crash(app_with_import_hook):
    broken = [
        {"info": {"competition_name": "id 없음", "deadline": "2026-12-20"}, "url": "https://a.example/1"},
        {"id": "x", "info": "딕셔너리가 아님"},
        "문자열",
        {"id": "y", "info": {"competition_name": "URL 중복", "deadline": "2026-02-30"}, "url": "https://a.example/1"},
        {"id": "z", "info": {"competition_name": "목록 값", "prize_details": ["리스트"],
                             "participation_type": "개인", "max_team_members": "25명"},
         "url": "https://a.example/2"},
    ]
    at = AppTest.from_file(app_with_import_hook, default_timeout=60)
    at.session_state["_test_import"] = broken
    run(at)
    assert at.session_state["_test_result"] == 3  # 건너뛴 개수
    saved = at.session_state["saved"]
    assert [r["info"]["competition_name"] for r in saved] == ["id 없음", "목록 값"]
    assert all(r["id"] for r in saved)
    assert saved[1]["info"]["max_team_members"] == "공고에 미기재"  # 모순 정리 규칙도 적용
    run(at)  # 다시 그려도 오류 없음


def test_script_rendered_site_is_read_again_through_reader(monkeypatch):
    """씽굿처럼 빈 틀만 오는 사이트: 앱이 자동으로 읽기 서비스로 다시 읽어 분석까지 가는지 (인터넷·AI 없이)."""
    import extractor
    import fetcher

    shell = ('<html><head><title>씽굿</title><meta name="description" content="대학생 공모전 사이트의 공모전 '
             '카테고리. 접수중 공모를 분야별로 탐색하고 참가 기회를 놓치지 마세요. 아이디어 디자인 공모 일정 확인">'
             '</head><body><div id="app"></div></body></html>')
    seen = {}
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-used")
    monkeypatch.setattr(fetcher, "fetch_html", lambda url: shell)
    monkeypatch.setattr(fetcher, "fetch_rendered_text",
                        lambda url: ("읽기 서비스로 읽은 공모전", "접수기간 2026-12-01 ~ 2026-12-20\n참가자격 대학생\n" * 5))

    def fake_extract(title, body, url=""):
        seen["title"], seen["body"] = title, body
        info = {k: "공고에 미기재" for k in extractor.ContestInfo.model_fields}
        info.update(competition_name="읽기 서비스로 읽은 공모전", deadline="2026-12-20")
        return info

    monkeypatch.setattr(extractor, "extract_info", fake_extract)
    at = AppTest.from_file(APP, default_timeout=60)
    at.query_params["url"] = "https://www.thinkcontest.com/thinkgood/user/contest/view.do?contest_pk=1"
    run(at)
    assert seen["title"] == "읽기 서비스로 읽은 공모전" and "접수기간" in seen["body"]
    assert at.session_state["current"]["info"]["competition_name"] == "읽기 서비스로 읽은 공모전"


def test_logo_opens_first_screen_and_back():
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["saved"] = [record("a", "공모전 A")]
    run(at)
    assert not any("공모전 공고, 링크 하나로" in m.value for m in at.markdown)  # 저장한 공고가 있으면 보관함
    run(next(b for b in at.button if b.key == "logobtn_side").click())
    assert at.session_state["show_home"] is True
    assert any("공모전 공고, 링크 하나로" in m.value for m in at.markdown)  # 로고 → 첫 화면
    run(button(at, "내 보관함 보기 (1)").click())
    assert at.session_state["show_home"] is False


def _fake_browser(monkeypatch, uid, backup):
    """브라우저 저장소 컴포넌트를 흉내 냅니다: 처음부터 uid와 백업을 돌려주는 것처럼."""
    import json as _json
    import streamlit.components.v1 as components_v1

    def declare(name, path=None, url=None):
        def component(**kwargs):
            if name == "local_storage":
                return {"uid": uid, "data": _json.dumps(backup, ensure_ascii=False) if backup else None}
            return kwargs.get("default")
        return component

    monkeypatch.setattr(components_v1, "declare_component", declare)


def test_saved_list_goes_to_sqlite_and_comes_back(monkeypatch, tmp_path):
    import storage
    monkeypatch.setenv("AUTO_SPEC_DB", str(tmp_path / "app.db"))
    uid = "33333333-aaaa-4bbb-8ccc-000000000003"

    # 1) 데이터베이스는 비어 있고 브라우저 백업만 있음 (서버가 다시 시작된 상황) → 백업에서 되살려 DB에 저장
    _fake_browser(monkeypatch, uid, [record("a", "백업에 있던 공모전")])
    at = run(AppTest.from_file(APP, default_timeout=60))
    run(at)  # 불러온 뒤 다시 그리는 차례
    assert [r["id"] for r in storage.load_records(uid)] == ["a"]

    # 2) 진행 상태를 바꾸면 SQLite에도 반영
    at.session_state["saved"][0]["status"] = "지원 예정"
    run(at)
    assert storage.load_records(uid)[0]["status"] == "지원 예정"

    # 3) 새 접속, 브라우저 백업 없음 → SQLite에서 불러옴
    _fake_browser(monkeypatch, uid, [])
    at2 = run(AppTest.from_file(APP, default_timeout=60))
    run(at2)
    assert [r["info"]["competition_name"] for r in at2.session_state["saved"]] == ["백업에 있던 공모전"]
    assert at2.session_state["saved"][0]["status"] == "지원 예정"


def test_fake_account_id_from_browser_cannot_read_or_overwrite(monkeypatch, tmp_path):
    """브라우저 식별 번호를 'acct-남의아이디'로 바꿔도 그 계정 목록을 읽거나 덮어쓰지 못함."""
    import storage
    monkeypatch.setenv("AUTO_SPEC_DB", str(tmp_path / "app.db"))
    storage.create_account("victim", "password-123")
    storage.replace_records(storage.account_owner("victim"), [record("v", "피해자 공고")])

    _fake_browser(monkeypatch, "acct-victim", [record("x", "공격자가 넣은 공고")])
    at = run(AppTest.from_file(APP, default_timeout=60))
    run(at)
    assert at.session_state["uid"] is None
    assert all(r["id"] != "v" for r in at.session_state["saved"])               # 남의 목록이 안 보임
    assert [r["id"] for r in storage.load_records("acct-victim")] == ["v"]      # 남의 목록이 안 바뀜


def test_signup_moves_guest_list_into_account_and_logout(monkeypatch, tmp_path):
    import storage
    monkeypatch.setenv("AUTO_SPEC_DB", str(tmp_path / "acct.db"))
    uid = "44444444-aaaa-4bbb-8ccc-000000000004"
    _fake_browser(monkeypatch, uid, [record("g", "손님일 때 저장한 공모전")])
    at = run(AppTest.from_file(APP, default_timeout=60))
    run(at)

    run(next(b for b in at.button if b.key == "login_open").click())     # 사이드바 '로그인 / 회원가입'
    assert at.session_state["page"] == "login"
    at.text_input(key="signup_id").input("tester_01")
    at.text_input(key="signup_pw").input("password-123")
    at.text_input(key="signup_pw2").input("password-123")
    run(next(b for b in at.button if b.label == "가입하기").click())
    assert at.session_state["user"] == "tester_01"
    assert at.session_state["token"]                                     # 로그인 유지 토큰 발급
    owner = storage.account_owner("tester_01")
    assert [r["id"] for r in storage.load_records(owner)] == ["g"]       # 손님 목록이 계정으로

    run(next(b for b in at.button if b.key == "profbtn").click())        # '내 계정'
    page = " ".join(m.value for m in at.markdown)
    assert "tester_01" in page and "저장한 공고" in page
    run(button(at, "로그아웃").click())
    assert at.session_state["user"] is None
    assert storage.user_from_session(at.session_state["token"] or "x") is None


def test_wrong_password_is_limited(monkeypatch, tmp_path):
    import storage
    monkeypatch.setenv("AUTO_SPEC_DB", str(tmp_path / "limit.db"))
    storage.create_account("victim", "password-123")
    _fake_browser(monkeypatch, "55555555-aaaa-4bbb-8ccc-000000000005", [])
    at = run(AppTest.from_file(APP, default_timeout=60))
    run(at)
    run(next(b for b in at.button if b.key == "login_open").click())
    for _ in range(6):
        at.text_input(key="login_id").input("victim")
        at.text_input(key="login_pw").input("wrong-guess")
        run(next(b for b in at.button if b.label == "로그인").click())
    assert at.session_state["login_fails"] == 5                         # 5번 넘게는 시도조차 안 함
    assert any("너무 많이" in e.value for e in at.error)
    at.text_input(key="login_pw").input("password-123")                 # 맞는 비밀번호도 이번 접속에선 막힘
    run(next(b for b in at.button if b.label == "로그인").click())
    assert at.session_state["user"] is None


def test_only_new_examples_are_offered_when_some_are_already_added():
    import json as _json
    examples = _json.loads((ROOT / "examples" / "it_contests.json").read_text(encoding="utf-8"))
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["saved"] = [dict(e) for e in examples[:6]]   # 예전에 6개만 넣어 둔 사람
    at.session_state["show_home"] = True
    run(at)
    more = next(b for b in at.button if "더 넣기" in b.label)
    assert more.label == f"예시 공고 {len(examples) - 6}개 더 넣기"
    run(more.click())
    assert len(at.session_state["saved"]) == len(examples)          # 겹치지 않고 전부


def test_visitor_with_old_six_examples_gets_all_examples_on_next_visit(monkeypatch, tmp_path):
    import json as _json
    monkeypatch.setenv("AUTO_SPEC_DB", str(tmp_path / "ex.db"))
    examples = _json.loads((ROOT / "examples" / "it_contests.json").read_text(encoding="utf-8"))
    mine = record("m", "내가 직접 저장한 공모전")
    _fake_browser(monkeypatch, "66666666-aaaa-4bbb-8ccc-000000000006", [mine] + examples[:6])
    at = run(AppTest.from_file(APP, default_timeout=60))
    run(at)
    saved = at.session_state["saved"]
    assert sum(1 for r in saved if r.get("example")) == len(examples)   # 6개 → 전부(10개)
    assert any(r["id"] == "m" for r in saved)                           # 내 공고는 그대로


def test_visitor_who_cleared_examples_does_not_get_them_back(monkeypatch, tmp_path):
    monkeypatch.setenv("AUTO_SPEC_DB", str(tmp_path / "ex2.db"))
    _fake_browser(monkeypatch, "77777777-aaaa-4bbb-8ccc-000000000007", [record("m", "내 공모전")])
    at = run(AppTest.from_file(APP, default_timeout=60))
    run(at)
    assert not any(r.get("example") for r in at.session_state["saved"])


def test_enter_to_analyze_hook_matches_toolbar():
    """Enter로 분석은 components/clipboard가 '.st-key-toolbar_box' 안의 입력칸을 찾아 동작함.
    입력칸을 감싼 칸 이름(key)이나 부품이 바뀌면 조용히 멈추므로 둘이 맞는지 확인."""
    component = (ROOT / "components" / "clipboard" / "index.html").read_text(encoding="utf-8")
    app_code = (ROOT / "app.py").read_text(encoding="utf-8")
    assert ".st-key-toolbar_box" in component and 'key="toolbar_box"' in app_code
    assert 'st.form("toolbar"' in app_code and "c_url.text_area(" in app_code  # Ctrl+Enter 제출은 form 안 text_area에서만
    assert "_clipboard(" in app_code


def test_applied_notice_is_not_counted_as_urgent():
    """5차 평가: '지원 완료'로 바꾼 공고도 '마감 임박'에 세던 문제."""
    from datetime import date, timedelta
    soon = (date.today() + timedelta(days=3)).isoformat()
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["saved"] = [record("a", "공모전 A", deadline=soon),
                                 dict(record("b", "공모전 B", deadline=soon), status="지원 완료")]
    run(at)
    urgent = next(b for b in at.button if b.label.startswith("마감 임박"))
    assert urgent.label.split()[-1] == "1", urgent.label


def test_memo_is_saved_on_record_and_shown_on_card():
    """교안 5교시: 저장한 공고에 메모를 남기면 기록에 들어가고 카드·검색에 보임."""
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["saved"] = [record("a", "메모 공모전"), record("b", "다른 공모전")]
    run(at)
    run(next(b for b in at.button if b.label == "열기").click())
    memo = next(t for t in at.text_area if t.key == "memo_a")
    run(memo.input("팀원 2명 구하기"))
    assert next(r for r in at.session_state["saved"] if r["id"] == "a")["memo"] == "팀원 2명 구하기"
    run(button(at, "← 보관함으로").click())
    assert "팀원 2명 구하기" in " ".join(m.value for m in at.markdown)
    run(next(t for t in at.text_input if t.label == "검색").input("팀원"))
    assert len([b for b in at.button if b.label == "열기"]) == 1


def test_compare_view_shows_notices_side_by_side():
    """교안 5교시: 공고 2~3개를 골라 마감·상금·서류를 나란히 비교."""
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["saved"] = [record("a", "비교 공모전 A", prize_details="대상 100만원"),
                                 dict(record("b", "비교 공모전 B", required_documents="기획서"), memo="포트폴리오 필요")]
    at.session_state["view"] = "비교"
    run(at)
    page = " ".join(m.value for m in at.markdown)
    assert "<table class=\"compare\"" in page
    assert "비교 공모전 A" in page and "비교 공모전 B" in page and "기획서" in page and "포트폴리오 필요" in page


def test_calendar_export_buttons():
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["saved"] = [record("a", "남은 공모전", deadline="2099-01-10"),
                                 record("b", "지난 공모전", deadline="2020-01-10")]
    at.session_state["view"] = "캘린더"
    run(at)
    labels = [d.proto.label for d in at.get("download_button")]
    assert "남은 마감일 1개를 내 달력으로 (.ics)" in labels  # 지난 마감은 빼고

    at.session_state["current"] = at.session_state["saved"][0]
    run(at)
    assert "달력 파일 받기 (.ics)" in [d.proto.label for d in at.get("download_button")]
    assert any("calendar.google.com" in b.proto.url for b in at.get("link_button"))


def test_detail_shows_evidence_and_needs_check_and_edit_removes_it():
    rec = record("a", "근거 공모전", participant_eligibility="대학생", prize_details="대상 100만원",
                 evidence={"participant_eligibility": "전국 대학생 누구나", "prize_details": "", "deadline": ""})
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["saved"] = [rec]
    at.session_state["current"] = rec
    run(at)
    page = " ".join(m.value for m in at.markdown)
    assert "원문 “전국 대학생 누구나”" in page
    assert "확인 필요: 원문에서 이 내용을 찾지 못했어요" in page  # 시상 근거 없음
    assert "원문에서 날짜 확인 필요" in page  # 마감일 근거 없음

    run(button(at, "수정").click())
    prize_box = next(t for t in at.text_area if t.value == "대상 100만원")
    prize_box.input("대상 120만원")
    run(next(b for b in at.button if b.label == "저장").click())
    evidence = at.session_state["current"]["info"]["evidence"]
    assert "prize_details" not in evidence and "participant_eligibility" in evidence


def test_weekly_brief_lists_this_weeks_todos_in_order():
    """교안 5교시 현황 대시보드: 7일 안에 마감되는데 아직 지원 안 한 공고만, 급한 순으로."""
    from datetime import date, timedelta
    def due(n):
        return (date.today() + timedelta(days=n)).isoformat()
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["saved"] = [
        dict(record("b", "공모전 B", deadline=due(5)), status="지원 예정"),
        record("a", "공모전 A", deadline=due(2)),
        dict(record("c", "공모전 C", deadline=due(3)), status="지원 완료"),  # 이미 지원 → 할 일 아님
        record("d", "공모전 D", deadline=due(20)),  # 7일 넘게 남음
        record("e", "공모전 E", deadline=due(-1)),  # 이미 마감
    ]
    run(at)
    text = " ".join(m.value for m in at.markdown)
    assert "이번 주 할 일" in text and "7일 안에 마감 <b>2</b>개" in text and "지원 예정 <b>1</b>개" in text
    todo_keys = [b.key for b in at.button if (b.key or "").startswith("todo_open_")]
    assert todo_keys == ["todo_open_a", "todo_open_b"]
    assert "지원할지 정하기" in text and "제출 준비" in text

    run(next(b for b in at.button if b.key == "todo_open_a").click())  # 줄을 누르면 그 공고가 열림
    assert at.session_state["current"]["id"] == "a"


def test_weekly_brief_shows_next_deadline_when_week_is_free():
    from datetime import date, timedelta
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["saved"] = [record("d", "공모전 D", deadline=(date.today() + timedelta(days=12)).isoformat())]
    run(at)
    text = " ".join(m.value for m in at.markdown)
    assert "7일 안에 마감되는 공고가 없어요." in text and "공모전 D" in text and "D-12" in text


def test_document_checklist_is_split_saved_and_shown_in_weekly_brief():
    """12-11: 제출 서류를 체크 칸으로. 지원 예정 공고는 '이번 주 할 일'에 'n/m 준비'."""
    from datetime import date, timedelta
    from extractor import split_documents
    assert split_documents("참가신청서, 기획서(PDF, HWP), 재학증명서") == ["참가신청서", "기획서(PDF, HWP)", "재학증명서"]
    assert split_documents("- 참가신청서\n- 개인정보 동의서\n1) 작품 파일") == ["참가신청서", "개인정보 동의서", "작품 파일"]
    assert split_documents("공고에 미기재") == []

    soon = (date.today() + timedelta(days=3)).isoformat()
    at = AppTest.from_file(APP, default_timeout=60)
    rec = dict(record("a", "공모전 A", deadline=soon, required_documents="참가신청서, 기획서"), status="지원 예정")
    at.session_state["saved"] = [rec]
    run(at)
    assert "서류 0/2 준비" in " ".join(m.value for m in at.markdown)
    run(next(b for b in at.button if b.key == "todo_open_a").click())
    boxes = [c for c in at.checkbox if (c.key or "").startswith("doc_a_")]
    assert [c.label for c in boxes] == ["참가신청서", "기획서"]
    run(boxes[0].check())
    assert at.session_state["saved"][0]["docs_done"] == ["참가신청서"]
    run(next(c for c in at.checkbox if c.key == "doc_a_1").check())
    assert [t.value for t in at.toast][-1] == "제출 서류 2/2 준비 — 모두 준비했어요!"


def test_share_link_opens_notice_for_teammate_who_can_save_it(monkeypatch, tmp_path):
    """12-11: 공유 링크 → 받은 사람 화면에 공고가 열리고 '저장'으로 자기 보관함에 넣음. 메모는 안 감."""
    import storage
    monkeypatch.setenv("AUTO_SPEC_DB", str(tmp_path / "app.db"))
    monkeypatch.delenv("TURSO_DATABASE_URL", raising=False)
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["saved"] = [dict(record("a", "공모전 A"), memo="내 메모")]
    run(at)
    run(next(b for b in at.button if (b.key or "").startswith("open_a")).click())
    run(next(b for b in at.button if b.key == "make_share").click())
    link = next(c.value for c in at.code if "?share=" in c.value)
    code = link.split("?share=")[1]

    friend = AppTest.from_file(APP, default_timeout=60)
    friend.query_params["share"] = code
    run(friend)
    assert friend.session_state["current"]["info"]["competition_name"] == "공모전 A"
    assert "팀원이 링크로 공유한 공고예요." in " ".join(m.value for m in friend.markdown)
    run(button(friend, "저장").click())
    saved = friend.session_state["saved"]
    assert [r["info"]["competition_name"] for r in saved] == ["공모전 A"]
    assert "memo" not in saved[0] and "shared" not in saved[0]

    bad = AppTest.from_file(APP, default_timeout=60)
    bad.query_params["share"] = "abcdefghijkl"
    run(bad)
    assert bad.session_state["current"] is None
