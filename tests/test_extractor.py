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
