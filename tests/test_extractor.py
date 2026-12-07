"""extractor.py: AI 답 뒷정리 규칙 (AI는 부르지 않고 가짜 답으로 시험)."""
import extractor
from extractor import NOT_STATED, _fix_contradictions, find_urls


def fake_answer(**overrides):
    info = {key: NOT_STATED for key in extractor.ContestInfo.model_fields}
    info.update(overrides)
    return info


def test_individual_contest_cannot_have_team_size():
    info = fake_answer(participation_type="개인", max_team_members="25명", participant_eligibility="대학생")
    _fix_contradictions(info)
    assert info["max_team_members"] == NOT_STATED
    assert "25명" in info["participant_eligibility"]  # 숫자를 버리지 않고 옮겨 둠


def test_team_contest_keeps_team_size():
    info = fake_answer(participation_type="팀", max_team_members="4명")
    _fix_contradictions(info)
    assert info["max_team_members"] == "4명"


def test_find_urls_strips_korean_tail_and_punctuation():
    assert find_urls("홈페이지(https://a.kr/x)에서 접수.") == ["https://a.kr/x"]


def test_extract_info_post_processing(monkeypatch):
    """마감일 형식 검사, 공식 홈페이지 보정, 긴 본문 안내 문구."""
    monkeypatch.setattr(extractor, "_ask_model", lambda content: fake_answer(
        deadline=NOT_STATED, related_links=NOT_STATED))
    body = "공식 홈페이지: https://official.example\n" + "가" * (extractor.MAX_BODY_CHARS + 10)
    info = extractor.extract_info("제목", body, "https://source.example/1")
    assert info["official_homepage"] == "https://official.example"
    assert info["other_conditions"].startswith("(참고: 본문이 길어")  # '공고에 미기재'가 앞에 붙지 않음
    assert "https://source.example/1" not in info["related_links"]


def test_ask_model_turns_bad_deadline_into_not_stated(monkeypatch):
    class Parsed:
        def model_dump(self):
            return fake_answer(deadline="12월 말", participation_type="개인", max_team_members="3명")

    class Client:
        class responses:
            @staticmethod
            def parse(**kwargs):
                return type("R", (), {"output_parsed": Parsed()})()

    monkeypatch.setattr(extractor, "_get_client", lambda: Client)
    info = extractor._ask_model("본문")
    assert info["deadline"] == NOT_STATED
    assert info["max_team_members"] == NOT_STATED


def _fake_client(monkeypatch, **answer):
    class Parsed:
        def model_dump(self):
            return fake_answer(**answer)

    class Client:
        class responses:
            @staticmethod
            def parse(**kwargs):
                return type("R", (), {"output_parsed": Parsed()})()

    monkeypatch.setattr(extractor, "_get_client", lambda: Client)


def test_deadline_taken_from_period_when_start_date_given(monkeypatch):
    """AI가 접수 시작일을 마감일로 적어도 기간의 마지막 날짜로 바로잡음 (정확도 평가에서 나온 사례)."""
    _fake_client(monkeypatch, deadline="2026-12-01", contest_period="’26. 12. 1.(화) ∼ 12. 9.(수)")
    assert extractor._ask_model("본문")["deadline"] == "2026-12-09"


def test_not_stated_variants_are_unified(monkeypatch):
    _fake_client(monkeypatch, hosting_organization="공모에 미기재", contact_information="명시되지 않음",
                 submission_method="공모전에 명시 없음", other_conditions="주최사 확인 필요\n일부 항목은 공고에 미기재")
    info = extractor._ask_model("본문")
    assert info["hosting_organization"] == NOT_STATED and info["contact_information"] == NOT_STATED
    assert info["submission_method"] == NOT_STATED
    assert info["other_conditions"].startswith("주최사 확인 필요")  # 여러 줄 설명은 그대로 둠


def test_deadline_from_period_handles_short_and_missing_years():
    f = extractor.deadline_from_period
    assert f("2026. 12. 2.(수) ~ 2026. 12. 29(화)") == "2026-12-29"
    assert f("11. 5.(목) ~ 12. 7.(월)", "2026 제천시장배 대회") == "2026-12-07"  # 연도는 제목에서
    assert f("2026. 12. 20 ~ 1. 10") == "2027-01-10"                            # 해를 넘기는 기간
    assert f("2027년 1월 1일 ~ 2월 28일 23:59까지") == "2027-02-28"
    assert f("상시 모집") == NOT_STATED


def test_bare_domains_found_but_not_emails():
    text = "game.saaskr.com 에 공개 / 문의 contact@saaskr.com / https://a.kr/x"
    assert extractor.find_bare_domains(text) == ["https://game.saaskr.com"]
