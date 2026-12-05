# auto-spec — 프로젝트 정리 (Claude Code 작업용)

공모전 공고 URL을 넣으면 페이지를 가져와 본문을 정리하고, OpenAI API로 참가 자격·일정·상금·제출 서류 등을
항목별로 추출해 보여 주는 프로그램입니다. 지금은 공모전 위주이고, 나중에 채용·대외활동까지 넓힐 계획입니다.

- 배포 사이트: https://auto-spec-soyeon.streamlit.app (Streamlit Community Cloud, 무료)
- GitHub: https://github.com/kimsoyeon362-sudo/auto-spec (public, 기본 브랜치 `main`)
- 소유자: kimsoyeon362-sudo / 협업자: 팀원 1명 (UI 수정 담당 예정, GitHub Settings → Collaborators 참고)
- `main`에 push하면 1~2분 안에 사이트에 자동 반영됩니다.

## 파일 구조

| 파일 | 역할 |
|---|---|
| `app.py` | **웹 버전 (Streamlit) — 배포되는 메인 파일.** UI 작업은 거의 여기서 함 |
| `fetcher.py` | URL 접속, HTML 가져오기 (브라우저 헤더, 403 재시도, EUC-KR/cp949 인코딩 처리, truststore 선택 사용) |
| `parser.py` | HTML에서 제목·본문 추출 (메뉴·광고 제거, 점수로 본문 영역 선택). `ParseError` |
| `extractor.py` | OpenAI `responses.parse` + Pydantic `ContestInfo`로 항목 추출. `ExtractError`, `NOT_STATED="공고에 미기재"` |
| `ui.py` | 데스크톱 버전 (tkinter + sv-ttk). 원래 만든 UI. 웹 배포와 무관하지만 지우지 말 것 |
| `main.py` | 터미널 버전 |
| `requirements.txt` | 웹 배포용 (streamlit, requests, beautifulsoup4, openai, pydantic, python-dotenv) |
| `requirements-desktop.txt` | 데스크톱용 (`-r requirements.txt` + sv-ttk) |
| `.streamlit/config.toml` | 테마 (현재 흰 바탕 + 파란 포인트) |
| `.streamlit/secrets.toml.example` | Secrets 형식 예시 |

분석 흐름: `fetch_html(url)` → `parse_html(html, url)` → `extract_info(title, body, url)` → dict(16개 키).
키 목록과 한글 라벨은 `app.py`의 `LABELS`, 섹션 묶음은 `SECTIONS` 참고. 분석 로직 파일 3개는 웹·데스크톱·터미널이 공유하므로
고칠 때 세 버전 모두 영향을 받는다는 점에 주의.

## 실행 / 배포

```bash
pip install -r requirements.txt
# .env.example을 .env로 복사하고 OPENAI_API_KEY 입력 (.env는 절대 커밋 금지)
streamlit run app.py            # http://localhost:8501
python ui.py                    # 데스크톱 버전 (requirements-desktop.txt 필요)
```

- Python 3.10 이상 필수 (`str | None` 문법, 그리고 3.9 이하에서는 `parser.py`가 내장 parser 모듈과 이름이 겹침).
  Streamlit Cloud는 Python 3.12로 설정되어 있음.
- API 키: 배포 환경은 Streamlit Cloud 앱 설정 → Secrets에 `OPENAI_API_KEY`, `OPENAI_MODEL`(선택), `APP_PASSWORD`(선택).
  `app.py` 맨 위 `load_secrets_to_env()`가 Secrets 값을 환경 변수로 옮겨서 `extractor.py`가 그대로 읽음.
- `APP_PASSWORD`를 넣으면 비밀번호를 아는 사람만 분석 가능 (공개 링크라 API 요금 보호용). 현재는 설정 안 함.
- 커밋하면 안 되는 것: `.env`, `.venv/`, `.streamlit/secrets.toml`, `saved_contests.json`(개인 데이터), `*_debug.html` — `.gitignore`에 들어 있음.

## app.py 구조 (UI 수정 가이드)

위에서부터 순서대로:
1. Secrets → 환경 변수, 분석 모듈 import
2. **색 상수**: `ACCENT`(포인트 컬러, 현재 `#2563EB`) 하나만 바꾸면 버튼·D-day·링크 색이 함께 바뀜.
   `.streamlit/config.toml`의 `primaryColor`도 같이 바꿔야 Streamlit 기본 버튼 색이 맞음.
   그 외 `TEXT #37352F`, `MUTED #787774`, `SIDEBAR/CELL #F7F7F5`, `BORDER #E9E9E7` (노션 톤)
3. `LABELS`, `SECTIONS`, `EDIT_SECTIONS`, `SAMPLE`(샘플 공고 데이터)
4. **CSS** (`st.markdown("<style>…")`) — 스타일 수정은 대부분 여기
5. 도움 함수: `days_left`(KST 기준), `find_apply_url`, `link_lines_html`, `dday_text`, `badge_html`, `prize_summary`, `team_summary`
6. 상태(`st.session_state`: `saved`, `current`, `editing`, `status`), 저장·삭제(`st.dialog`), `run_analysis`
7. 화면 함수: `render_toolbar`(URL 입력) / `render_list`+`render_card`(왼쪽 목록) /
   `render_header`, `render_summary`(요약 카드 4개), `render_actions`, `render_sections`, `render_edit_form`, `render_welcome`(첫 화면) / `render_statusbar`
8. 맨 아래 화면 조립 (헤더 로고 → 툴바 → 좌우 2단)

구현상 주의:
- 목록 카드 클릭은 `st.container(key="card_<id>")` 안에 투명 `st.button`을 카드 전체에 덮는 CSS 트릭
  (`[class*="st-key-card"] .stButton {position:absolute; inset:0}`). 선택된 카드는 key가 `cardsel_<id>`.
  key 이름을 바꾸면 CSS 선택자도 같이 바꿔야 함.
- 왼쪽 패널은 `st.container(key="sidebar")` → CSS `.st-key-sidebar`.
- Streamlit 1.50+ API 사용 (`width="stretch"`, `st.segmented_control`, `st.container(key=…)`, `st.dialog`).
  `use_container_width`는 쓰지 말 것. `st.container(height=None)`은 이 버전에서 오류 → 높이 지정 시 정수만.
- 사용자가 입력한 값을 HTML로 넣을 때는 항상 `esc()`(html.escape)로 감쌀 것.

## 지금까지 진행 상황 (2026-11-25 기준)

1. 원래 tkinter 데스크톱 앱(`ui.py`)으로 만듦 → 웹 배포를 위해 Streamlit `app.py` 추가
2. GitHub 저장소 생성·업로드, Streamlit Cloud 배포, Secrets에 API 키 등록, 팀원 협업자 초대(수락 완료)
3. 웹 UI를 데스크톱 UI 구조로 옮김 (URL 바 / 저장 목록 / 상세 / 상태줄, 수정·저장·삭제·복사·샘플)
4. UI 개선: 상세 상단 요약 카드(남은 기간·상금·참가 방식·참가 대상), 카드형 목록 + 전체/마감 임박/마감 필터,
   첫 화면 사용법 3단계 + 샘플 체험 버튼, auto-spec 로고 헤더
5. 색 테마: 다크+민트(B안) 시도 → 사용자 피드백 "컬러가 애매" → **현재 노션 스타일(흰 바탕 + 파란 포인트)**.
   사용자는 "노션처럼 깔끔한데 포인트 컬러가 있는" 느낌을 원함. 포인트 색은 아직 확정 아님
6. 테스트: 링커리어 공고(https://linkareer.com/activity/365472) 분석 → 저장 → 카드 표시까지 배포 사이트에서 정상 확인

## 남은 일 / 알려진 문제

- [ ] **올콘(all-con.co.kr) 등 일부 사이트 SSL 오류**: 서버가 중간 인증서를 빠뜨린 사이트는 Windows(로컬, truststore)에서는
      되지만 Streamlit Cloud(리눅스)에서는 "보안 인증서를 확인하지 못했어요" 오류. 해결안: 해당 오류일 때만 인증서 검증 없이
      재시도하거나 중간 인증서 보완 처리. 보안 검사를 끄는 방식이라 사용자 결정 필요 (아직 미결정)
- [ ] 카드가 여러 개일 때 클릭으로 공고 전환되는지 미확인 (카드 1개 상태로만 테스트함)
- [ ] 저장 목록이 세션에만 있어서 새로고침·재배포 시 사라짐 (지금은 JSON 내보내기/불러오기로 대응).
      영구 저장이 필요하면 Supabase, Google Sheets 등 외부 저장소 검토
- [ ] `prize_summary`: '총상금' 줄이 없으면 첫 줄을 보여 줘서 샘플에서는 "대상 1팀: 100만원"처럼 나옴
- [ ] 포인트 컬러 최종 결정, 세부 UI 다듬기 (팀원과 분담)
- [ ] 채용·대외활동 공고까지 확장 (현재 추출 스키마 `ContestInfo`는 공모전 전용)
- 소유자의 기존 로컬 작업 폴더(opportunity_scraper)는 git 저장소가 아님.
  팀원과 함께 작업하려면 이 저장소를 clone한 폴더에서 작업하고 `.env`만 복사해 둘 것을 권장

## 협업 규칙

- 작업 시작 전 항상 `git pull`로 최신 코드 받기. UI가 `app.py` 한 파일에 몰려 있어서 동시에 고치면 충돌 → 작업 전 팀원과 공유
- 커밋 메시지는 한국어로 무엇을 바꿨는지 한 줄 요약 + 필요하면 bullet
- push하면 바로 공개 사이트에 반영되므로, 큰 변경은 로컬에서 `streamlit run app.py`로 확인 후 push
