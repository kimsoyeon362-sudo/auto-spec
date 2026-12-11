"""extractor.py: AI 답 뒷정리 규칙 (AI는 부르지 않고 가짜 답으로 시험)."""
import extractor
from extractor import NOT_STATED, _fix_contradictions, find_urls


def fake_answer(**overrides):
    info = {key: NOT_STATED for key in extractor.ContestInfo.model_fields}
    info["evidence"] = {}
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
    monkeypatch.setattr(extractor, "_ask_model", lambda content, body=None: fake_answer(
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


def test_period_dates_handles_short_and_missing_years():
    def f(period, title=""):  # 접수 기간의 마지막 날짜 = 마감일
        dates = extractor.period_dates(period, title)
        return dates[-1] if dates else NOT_STATED
    assert f("2026. 12. 2.(수) ~ 2026. 12. 29(화)") == "2026-12-29"
    assert f("11. 5.(목) ~ 12. 7.(월)", "2026 제천시장배 대회") == "2026-12-07"  # 연도는 제목에서
    assert f("2026. 12. 20 ~ 1. 10") == "2027-01-10"                            # 해를 넘기는 기간
    assert f("2027년 1월 1일 ~ 2월 28일 23:59까지") == "2027-02-28"
    assert f("상시 모집") == NOT_STATED


def test_bare_domains_found_but_not_emails():
    text = "game.saaskr.com 에 공개 / 문의 contact@saaskr.com / https://a.kr/x"
    assert extractor.find_bare_domains(text) == ["https://game.saaskr.com"]


def test_labeled_hosts_are_found_but_not_phrases():
    f = extractor.find_labeled_hosts
    assert f("■ 주최 saaskr • 주관 엠제이커넥트 • 협력 루미코딩") == "주최: saaskr / 주관: 엠제이커넥트"
    assert f("주 최 : 한국콘텐츠진흥원\n주 관 : (주)아이디어랩") == "주최: 한국콘텐츠진흥원 / 주관: (주)아이디어랩"
    assert f("○ 주최/주관 : 과학기술정보통신부") == "주최: 과학기술정보통신부"
    for text in ["주최 측과 감독이 평가합니다", "반드시 주최사 홈페이지를 확인", "주최사를 소개해주세요", "주최하는 기관"]:
        assert f(text) == ""


def test_labeled_host_overrides_wrong_ai_answer(monkeypatch):
    _fake_client(monkeypatch, hosting_organization="루미코딩")
    info = extractor.extract_info("제목", "■ 주최 saaskr • 주관 엠제이커넥트\n본문", "")
    assert info["hosting_organization"] == "주최: saaskr / 주관: 엠제이커넥트"


def test_unlabeled_ai_host_is_replaced_by_contact(monkeypatch):
    """본문에 '주최' 표기가 없는데 AI가 적은 주최는 추측이라 버리고 문의처 기관으로 채움 (추정 표시)."""
    _fake_client(monkeypatch, competition_name="앱 서비스기획 공모전", hosting_organization="주최: 부산지역 대학",
                 contact_organization="앵커사업단")
    info = extractor.extract_info("제목", "참가대상: 부산지역 대학\n문의: 앵커사업단 051-000-0000", "")
    assert info["hosting_organization"] == "(문의처 기준) 앵커사업단"


def test_host_filled_from_title_then_contact(monkeypatch):
    _fake_client(monkeypatch, competition_name="2026 한전KPS 환경사랑 공모전",
                 organization_in_title="한전KPS", contact_organization="환경팀")
    info = extractor._ask_model("본문")
    assert info["hosting_organization"] == "(공모전 이름 기준) 한전KPS"  # AI가 이름에서 고른 기관은 추정 표시
    assert "organization_in_title" not in info and "contact_organization" not in info  # 보조 항목은 화면에 안 나감

    _fake_client(monkeypatch, competition_name="제14회 한옥디자인 국제 공모전",
                 organization_in_title="한옥건축학회", contact_organization="사단법인 한옥건축학회")
    info = extractor._ask_model("본문")  # 이름에 없는 기관을 '이름 속 기관'이라고 답하면 쓰지 않음
    assert info["hosting_organization"] == "(문의처 기준) 사단법인 한옥건축학회"


def test_host_phrase_with_and_is_not_a_label():
    assert extractor.find_labeled_hosts("주최 및 심사위원 판단에 따라 제외") == ""


def test_host_from_title_rules_and_generic_contact(monkeypatch):
    _fake_client(monkeypatch, competition_name="2026 제천시장배 전국 e-스포츠 대회")
    assert extractor.extract_info("t", "본문", "")["hosting_organization"] == "제천시"
    _fake_client(monkeypatch, competition_name="대만 단편영화 공모전", contact_organization="공모전 주최팀")
    assert extractor.extract_info("t", "문의: 공모전 주최팀", "")["hosting_organization"] == NOT_STATED


def test_labeled_host_keeps_names_starting_with_han_or_sa():
    """위비티 정리 칸 '주최/주관' 다음 줄의 기관명이 '한'·'사'로 시작해도 찾아야 함 (실제 조건 평가에서 발견)."""
    f = extractor.find_labeled_hosts
    assert f("응모대상\n제한없음\n주최/주관\n한전KPS\n후원/협찬") == "주최: 한전KPS"
    assert f("주최\n사단법인 한옥건축학회\n접수기간") == "주최: 사단법인 한옥건축학회"
    assert f("본 공모전을 주최한 기관은") == "" and f("주최 측 제공") == ""


def test_deadline_year_not_in_source_is_guessed_from_today():
    """연도 없이 '12월 20일까지'를 AI가 2023-12-20으로 적어 '마감됨'이 되던 문제 (교수 평가에서 지적)."""
    from datetime import date
    today = date(2026, 12, 8)
    info = fake_answer(deadline="2023-12-20")
    extractor.check_deadline_year(info, "접수: 12월 20일까지", today)
    assert info["deadline"] == "2026-12-20" and "추정" in info["other_conditions"]

    info = fake_answer(deadline="2023-01-10")                    # 해를 넘기는 날짜 → 다음 해
    extractor.check_deadline_year(info, "1월 10일 마감", today)
    assert info["deadline"] == "2027-01-10"

    info = fake_answer(deadline="2023-12-20")                    # 원문에 연도가 있으면 그대로 (진짜 지난 공고)
    extractor.check_deadline_year(info, "2023년 12월 20일 마감", today)
    assert info["deadline"] == "2023-12-20" and info["other_conditions"] == NOT_STATED


def test_sentence_after_host_label_is_not_a_host():
    assert extractor.find_labeled_hosts("주최 기관의 사정에 따라 일정이 바뀔 수 있습니다") == ""


def test_classify_input_keeps_pasted_notice_with_links_as_text():
    """접수 링크가 든 공고 글을 붙여 넣으면 링크만 분석하던 문제 (교수 평가에서 지적)."""
    f = extractor.classify_input
    notice = "2026 AI 아이디어 공모전\n■ 참가 대상: 대학생\n■ 접수 기간: 12월 1일 ~ 12월 20일\n" * 3 + \
             "■ 접수: https://forms.gle/abc123 에서 신청서를 제출하세요."
    assert len(notice) >= extractor.MIN_PASTED_TEXT and f(notice) == "text"
    assert f("https://www.wevity.com/?c=find&ix=1") == "url"
    assert f("[위비티] AI 공모전 https://www.wevity.com/?c=find&ix=1") == "url"   # 휴대폰 공유 문구
    assert f("www.wevity.com/?c=find&ix=1") == "url"
    assert f("htps//wevity.com/abc") == "bad_url"
    assert f("공모전 정리해 줘") == "short"


def test_title_word_used_as_host_is_marked_as_guess(monkeypatch):
    """링커리어 '국가시범도시 AI 공모전'이 주최 '국가시범도시'로 표시 없이 나오던 문제 (2차 평가 지적)."""
    _fake_client(monkeypatch, competition_name="2026 국가시범도시 AI 아이디어 공모전", organization_in_title="국가시범도시")
    info = extractor.extract_info("t", "참가 대상: 누구나\n접수: 12월 31일까지", "")
    assert info["hosting_organization"] == "(공모전 이름 기준) 국가시범도시"


def test_year_elsewhere_in_notice_does_not_skip_the_check():
    """전화번호·지난 수상작의 연도 숫자 때문에 연도 검사를 건너뛰던 문제 (2차 평가 지적)."""
    from datetime import date
    source = "AI 아이디어 공모전\n접수: 12월 20일까지\n2023년 수상작 전시 안내\n문의 010-2023-1111"
    info = fake_answer(deadline="2023-12-20")
    extractor.check_deadline_year(info, source, date(2026, 12, 8))
    assert info["deadline"] == "2026-12-20"

    info = fake_answer(deadline="2026-12-20")                     # 접수 문장에 연도가 있으면 그대로
    extractor.check_deadline_year(info, "공모전\n접수 기간: 2026-12-01 ~ 2026-12-20", date(2026, 12, 8))
    assert info["deadline"] == "2026-12-20" and info["other_conditions"] == NOT_STATED


def test_year_check_works_on_text_without_line_breaks():
    """한 줄 입력칸이 줄바꿈을 지워 '까지2023년'처럼 붙은 글에서도 연도 검사가 작동해야 함 (3차 평가에서 재현)."""
    from datetime import date
    today = date(2026, 12, 8)
    flat = "AI 공모전 접수 ~12월 20일까지2023년 대상 수상작 전시 / 문의 010-2023-1111 / 지난 대회: 2023년 5월~6월"
    info = fake_answer(deadline="2023-12-20")
    extractor.check_deadline_year(info, "\n" + flat, today)       # 제목 없음
    assert info["deadline"] == "2026-12-20" and "추정" in info["other_conditions"]

    for written in ["접수 기간: 2026. 12. 1.(월) ~ 12. 20.(일)", "마감 2026년 12월 20일", "접수기간 2026-12-01 ~ 2026-12-20"]:
        info = fake_answer(deadline="2026-12-20")                 # 날짜 앞 같은 문장에 연도 → 그대로
        extractor.check_deadline_year(info, "\n" + written, today)
        assert info["other_conditions"] == NOT_STATED, written


def test_poster_year_is_checked_against_page_title_only(monkeypatch):
    _fake_client(monkeypatch, deadline="2023-12-20", contest_period="2023.12.01 ~ 2023.12.20")
    info = extractor.extract_info_from_images("AI 포스터 공모전", [("image/png", b"x")])
    assert info["deadline"] != "2023-12-20" and "추정" in info["other_conditions"]


def test_site_name_is_not_used_as_host(monkeypatch):
    """링커리어 '담당자: 링커리어'가 '(문의처 기준) 링커리어'로 나오던 문제 (3차 평가 지적)."""
    _fake_client(monkeypatch, competition_name="국가시범도시 AI 공모전", contact_organization="링커리어")
    info = extractor.extract_info("t", "담당자: 링커리어\n접수: 12월 31일까지", "")
    assert info["hosting_organization"] == NOT_STATED


def test_summary_drops_foreign_chars_and_heading_lists(monkeypatch):
    _fake_client(monkeypatch, summary="국민 누구나参加 가능\n공모전 개최에 관한 정보 / 참가 자격 / 시상 내역\n대상 100만 원")
    info = extractor._ask_model("본문")
    assert info["summary"] == "국민 누구나 가능\n대상 100만 원"


def test_year_in_previous_sentence_without_da_ending_is_not_trusted():
    """4차 평가: 앞 문장이 '다.'로 끝나지 않으면('마쳤음.') 지난 대회 연도를 그대로 믿던 문제."""
    from datetime import date
    today = date(2026, 12, 8)
    for source in ["공모전\n지난 2023년 대회는 성황리에 마쳤음. 접수 마감: 12월 20일까지",
                   "공모전\n2023년 대회 결과 발표 완료 접수 마감 12월 20일"]:
        info = fake_answer(deadline="2023-12-20")
        extractor.check_deadline_year(info, source, today)
        assert info["deadline"] == "2026-12-20", source


def test_year_that_is_part_of_the_date_is_trusted():
    from datetime import date
    today = date(2026, 12, 8)
    for source, deadline in [("공모전\n접수 기간: 2025. 12. 08. (화) ~ 12. 28. (월)", "2025-12-28"),
                             ("공모전\n2025년 11월 1일부터 12월 20일 오후 6시까지", "2025-12-20"),
                             ("공모전\n마감 '25.12.20", "2025-12-20")]:
        info = fake_answer(deadline=deadline)
        extractor.check_deadline_year(info, source, today)
        assert info["deadline"] == deadline, source


def test_summary_keeps_hanja_money_units_and_drops_more_headings(monkeypatch):
    """4차 평가: '1,000万원'의 万을 지워 '1,000 원'이 되던 문제, 걸러지지 않던 소제목 나열."""
    _fake_client(monkeypatch, summary="1등 상금은 1,000万원입니다.\n공모 개요, 응모 자격 및 심사 기준\n주제는 AI 활용 아이디어입니다.")
    info = extractor._ask_model("본문")
    assert info["summary"] == "1등 상금은 1,000만원입니다.\n주제는 AI 활용 아이디어입니다."


def test_both_individual_and_team_is_kept():
    """5차 평가: 원문이 '개인 또는 팀'인데 AI가 '팀'만 고르던 문제."""
    for body in ["참가 형태: 개인 또는 팀(최대 4명)", "개인(1명) 또는 팀 참가 가능", "팀/개인 모두 가능"]:
        info = fake_answer(participation_type="팀")
        extractor.fix_participation_type(info, body)
        assert info["participation_type"] == "개인 또는 팀", body
    info = fake_answer(participation_type="팀")
    extractor.fix_participation_type(info, "팀 단위로만 참가 (개인정보 및 팀원 명단 제출)")
    assert info["participation_type"] == "팀"


def test_pasted_text_title_year_and_past_event_dates():
    """5차 평가: 붙여 넣은 글 첫 줄(제목)의 연도를 못 보고, 지난 대회 일정의 연도를 믿던 문제."""
    from datetime import date
    today = date(2026, 12, 8)
    info = fake_answer(deadline="2027-01-31")
    extractor.check_deadline_year(info, "\n[2027 청년 창업 아이디어 공모전]\n접수 마감 1월 31일\n지난 2025년 대회", today)
    assert info["deadline"] == "2027-01-31" and info["other_conditions"] == NOT_STATED

    info = fake_answer(deadline="2023-12-20")
    extractor.check_deadline_year(info, "공모전\n지난 대회 2023. 11. 1. ~ 12. 20. 성료\n올해 접수 12월 20일까지", today)
    assert info["deadline"] == "2026-12-20"


def test_site_ad_links_are_dropped():
    links = extractor._merge_links("https://linkareer.com/cover-letter/search\nhttps://www.insectcook.com", [], set())
    assert links == "https://www.insectcook.com"


def test_evidence_kept_only_when_quote_is_really_in_source():
    """AI가 낸 근거 문장을 코드가 원문과 대조: 띄어쓰기·기호 차이는 허용, 내용이 다르면 '확인 필요'("")."""
    body = "접수 마감 : 1월 10일(금) 18시까지\n참가자격 - 전국 대학생  누구나\n시상: 대상 100만원"
    info = fake_answer(deadline="2027-01-10", participant_eligibility="대학생", prize_details="대상 100만원",
                       evidence={"deadline": "접수 마감: 1월 10일(금) 18시", "participant_eligibility": "전국 대학생 누구나",
                                 "prize_details": "대상 200만원", "required_documents": "아무 문장"})
    extractor.verify_evidence(info, body)
    assert info["evidence"]["deadline"] == "접수 마감: 1월 10일(금) 18시"
    assert info["evidence"]["participant_eligibility"] == "전국 대학생 누구나"
    assert info["evidence"]["prize_details"] == ""  # 원문에 없는 금액 → 확인 필요
    assert "required_documents" not in info["evidence"]  # 공고에 미기재 항목은 근거도 없음


def test_deadline_evidence_must_contain_that_date():
    body = "접수 기간: 1월 2일 ~ 1월 20일\n결과 발표: 2월 1일"
    info = fake_answer(deadline="2027-01-20", evidence={"deadline": "결과 발표: 2월 1일"})
    extractor.verify_evidence(info, body)
    assert info["evidence"]["deadline"] == ""  # 원문에 있는 줄이지만 다른 날짜


def test_extract_info_verifies_evidence(monkeypatch):
    monkeypatch.setattr(extractor, "_ask_model", lambda content, body=None: fake_answer(
        prize_details="대상 50만원", evidence={"prize_details": "대상(1팀): 50만원"}))
    info = extractor.extract_info("제목", "시상 내역\n대상(1팀) : 50만 원\n")
    assert info["evidence"] == {"prize_details": "대상(1팀): 50만원"}  # '50만 원' 띄어쓰기 차이는 같은 문장으로 봄


def test_heading_only_quote_is_not_evidence():
    body = "■ 참가자격\nTrack 01 국민 누구나\n■ 시상내역\n대상 100만원"
    info = fake_answer(participant_eligibility="국민 누구나", prize_details="대상 100만원",
                       evidence={"participant_eligibility": "■ 참가자격", "prize_details": "■ 시상내역"})
    extractor.verify_evidence(info, body)
    assert info["evidence"] == {"participant_eligibility": "", "prize_details": ""}  # 소제목만 → 확인 필요


def test_source_lines_from_model_become_evidence(monkeypatch):
    _fake_client(monkeypatch, deadline="2027-01-10", deadline_source_line="마감: 2027. 1. 10.(일)")
    info = extractor._ask_model("본문")
    assert info["evidence"]["deadline"] == "마감: 2027. 1. 10.(일)"
    assert "deadline_source_line" not in info  # 근거 칸은 항목 목록에 섞이지 않음


def test_host_written_as_sentence_or_title_bracket():
    """12-11: '주최' 칸 없이 문장이나 이름 말머리로만 적힌 주최."""
    from extractor import find_sentence_hosts, find_title_host
    body = ("주최사를 소개해주세요\n대전정보문화산업진흥원은 대전 지역의 정보문화산업 진흥을 위해 설립된 기관으로,\n"
            "충남콘텐츠진흥원, 청주시문화산업진흥재단과 함께 본 공모전을 공동 주최합니다.")
    assert find_sentence_hosts(body) == "주최: 대전정보문화산업진흥원, 충남콘텐츠진흥원, 청주시문화산업진흥재단"
    assert find_sentence_hosts("주최 측과 함께 진행합니다") == ""
    assert find_title_host("[한국체육산업개발(주)] 공공데이터 활용 경진대회") == "한국체육산업개발(주)"
    assert find_title_host("[대전] NEXT GEUMSAN 해커톤") == ""  # 지역 말머리는 기관 아님
    assert find_title_host("[제3회] 매경 AI 광고 공모전") == ""


def test_run_on_lists_are_split_into_items():
    """12-11: 시상·일정·자격이 한 줄로 이어져 줄글처럼 보이던 것 → 항목으로 나눔."""
    from extractor import list_items
    assert list_items("총 상금 1,700만원 - 1위: 1,000만원, 2위: 500만원, 3위: 200만원") == \
        ["총 상금 1,700만원", "1위: 1,000만원", "2위: 500만원", "3위: 200만원"]
    assert list_items("Track 01 국민 누구나 (개인 참가) / Track 02 기업·대학") == ["Track 01 국민 누구나 (개인 참가)", "Track 02 기업·대학"]
    assert list_items("• 접수: 12.1 • 발표: 12.20") == ["접수: 12.1", "발표: 12.20"]
    # 이미 줄로 나뉜 목록은 쉼표로 더 쪼개지 않음
    assert list_items("종합 대상 : 1팀, 현금 1,000만 원\n우수상 : 각 1팀") == ["종합 대상 : 1팀, 현금 1,000만 원", "우수상 : 각 1팀"]
    # 숫자 없는 쉼표 나열, 한 덩어리 문장은 그대로
    assert list_items("대학(원)생, 졸업생") == ["대학(원)생, 졸업생"]
    assert list_items("국민 누구나") == ["국민 누구나"]
    assert list_items("공고에 미기재") == []
    # 구분 기호 없이 '단계 이름 + 날짜'가 이어진 일정 (12-11 새 공고 분석에서 발견)
    assert list_items("온라인 사전교육: '27.1.4. ~ 1.22. (3주) 대면 실습교육: '27.1.25. ~ 1.26.(2일) "
                      "팀별 멘토링 '27.1.27. ~ 1.28.(2일) 경진대회: '27.1.29.(1일)") == [
        "온라인 사전교육: '27.1.4. ~ 1.22. (3주)", "대면 실습교육: '27.1.25. ~ 1.26.(2일)",
        "팀별 멘토링 '27.1.27. ~ 1.28.(2일)", "경진대회: '27.1.29.(1일)"]
    assert list_items("2026.12.01 ~ 2026.12.31") == ["2026.12.01 ~ 2026.12.31"]
