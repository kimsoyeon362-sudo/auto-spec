# auto-spec — 프로젝트 정리 (Claude Code 작업용)

공모전 공고 URL(또는 공고 글)을 넣으면 페이지를 가져와 본문을 정리하고, OpenAI API로 참가 자격·일정·상금·제출 서류 등을
항목별로 추출해 보여 주고, 보관함에서 마감일·진행 상태로 관리하는 프로그램입니다.
지금은 공모전 위주이고, 나중에 채용·대외활동까지 넓힐 계획입니다.

- 배포 사이트: https://auto-spec-soyeon.streamlit.app (Streamlit Community Cloud, 무료)
- GitHub: https://github.com/kimsoyeon362-sudo/auto-spec (public, 기본 브랜치 `main`)
- 소유자: kimsoyeon362-sudo / 협업자: 팀원 1명 (UI 수정 담당 예정, GitHub Settings → Collaborators 참고)
- `main`에 push하면 1~2분 안에 사이트에 자동 반영됩니다. push할 때마다 GitHub Actions가 테스트를 돌립니다(Actions 탭).

## 파일 구조

| 파일 | 역할 |
|---|---|
| `app.py` | **웹 버전 (Streamlit) — 배포되는 메인 파일.** UI 작업은 거의 여기서 함 |
| `fetcher.py` | URL 접속·HTML 가져오기 (자바스크립트로 그리는 사이트는 `fetch_rendered_text`로 외부 읽기 서비스 사용) (브라우저 헤더, 403 재시도, EUC-KR/cp949). **내부 주소 차단**(`_ensure_public_host`, 리다이렉트도 매번 확인). 중간 인증서 빠진 사이트 보완(`_context_with_missing_intermediate`, 검사는 그대로). 포스터 이미지 받기 `fetch_image` |
| `parser.py` | HTML에서 제목·본문 추출. `ParseError` / 이미지로만 된 공고는 `ImageOnlyError`(`.images`) / 자바스크립트로 본문을 나중에 불러오는 사이트(씽굿·티핑)는 안내 문구로 `ParseError` |
| `extractor.py` | OpenAI `responses.parse` + Pydantic `ContestInfo`로 18개 항목 추출(중요 4항목은 바로 앞 `*_source_line` 칸에 원문 근거 줄도 받음 → `verify_evidence`가 원문과 대조해 `info["evidence"]`에 저장, 못 찾으면 "" = 확인 필요. 분야 `category`, 3줄 요약 `summary` 포함). `extract_info_from_images`(포스터), `_fix_contradictions`(AI 답 모순 정리), `NOT_STATED="공고에 미기재"` |
| `storage.py` | **SQLite 저장** (`data/auto_spec.db`, 방문자별 `user_id`로 구분). 테이블 `records` (메모 칸 `memo` 포함, 옛 DB는 열 때 칸을 자동 추가) |
| `ui_theme.py` | 색 상수와 화면 CSS(`PAGE_CSS`). 규칙 설명은 `DESIGN.md` |
| `calendar_export.py` | 마감일 .ics 파일(하루 종일 일정 + 전날·당일 아침 알림)과 구글 캘린더 '일정 추가' 링크 |
| `components/local_storage/` | 브라우저 식별 번호(uid)를 만들고, 저장 목록 백업을 localStorage에 보관 |
| `components/clipboard/` | 휴대폰용 '복사한 주소로 바로 분석' 버튼 |
| `examples/it_contests.json` | 예시 공고 10개 (위비티·링커리어·캠퍼스픽의 실제 IT 공모전을 이 앱으로 분석해 둔 것, 마감·임박·여유 골고루). 첫 화면·'기기 이동·백업'에서 넣고 '예시 지우기'로 삭제 |
| `tests/` | pytest 테스트 (인터넷·API 키 없이 동작). `python -m pytest` |
| `.github/workflows/tests.yml` | GitHub에 push할 때마다 테스트 자동 실행 |
| `ui.py` / `main.py` | 데스크톱(tkinter) / 터미널 버전. 웹 배포와 무관하지만 지우지 말 것 (분석 파일 3개를 같이 씀) |
| `requirements.txt` | 웹 배포용. **streamlit은 1.68.x로 고정**. truststore, cryptography 포함 |
| `requirements-dev.txt` | 테스트용 (`-r requirements.txt` + pytest) |
| `requirements-desktop.txt` | 데스크톱용 (`-r requirements.txt` + sv-ttk) |
| `.streamlit/config.toml` | 테마 (모노크롬: 흰 바탕 + Zinc 회색 + 딥 차콜 `#18181B`) — `ui_theme.py` 색 상수와 맞출 것 |

분석 흐름: `fetch_html(url)` → `parse_html(html, url)` → `extract_info(title, body, url)` → dict.
웹 버전 추가 흐름: `ImageOnlyError`면 `fetch_image`로 이미지 최대 4장 → `extract_info_from_images` /
주소 없는 긴 글(150자 이상)을 붙여 넣으면 `run_text_analysis`로 글 자체를 분석 /
AI 호출은 모두 `cached_extract`를 거침(같은 공고 6시간 재사용, 시간당 전체 제한).
분석 로직 파일 3개는 웹·데스크톱·터미널이 공유하므로 고칠 때 세 버전 모두 영향을 받는다는 점에 주의.

## 실행 / 테스트 / 배포

```bash
pip install -r requirements-dev.txt
# .env.example을 .env로 복사하고 OPENAI_API_KEY 입력 (.env는 절대 커밋 금지)
streamlit run app.py            # http://localhost:8501 (8501이 쓰이고 있으면 --server.port 8502)
python -m pytest                # 테스트 (약 1분, 요금 0원)
python ui.py                    # 데스크톱 버전 (requirements-desktop.txt 필요)
python eval/eval_wevity.py 15   # AI 정확도 측정 (실제 API 호출, 몇 분·요금 조금). --real: 실제 사용 조건
```

- **정확도 측정** (`eval/eval_wevity.py`): 위비티 공고의 정리 칸(주최/접수기간/1등 상금/홈페이지)을 정답으로 두고,
  그 칸을 지운 본문만 AI에 넣어 비교. 결과는 `eval/results/*.md` (json은 gitignore).
  2026-12-07: 개선 전 62% → 개선 후 67~76% (마감일 87→93~100%, 1등 상금 91→100%, 본문에 있는 홈페이지 50→100%).
  실제 사용 조건(`--real`, 위비티 정리 칸까지 AI에 전달): 2회 모두 주최·마감일·1등 상금·홈페이지 100% (2026-12-08).
  단, 정리 칸에 정답이 그대로 있어 쉬운 조건이므로 정리 칸이 없는 사이트는 위 '어려운 조건' 숫자에 가까움.
  `--holdout`: 규칙 수정에 쓴 공고(results/*.json)를 빼고 목록 2~4쪽에서 처음 보는 공고만 측정.
  2026-12-08 holdout 15개: 본문만 62%(주최 47%, 마감일 93%, 1등 상금 91%, 홈페이지 17%), 페이지 전체 98%. README 수치는 이것 기준.
  주최(어려운 조건)는 실행마다 53~73%로 흔들림. 위비티 본문 대부분에 주최가 안 적혀 있어서(정답이 본문에 없음) 한계가 있음.
- 주최 정하는 순서(`_fill_host`): 본문의 '주최 OO' 표기(`find_labeled_hosts`, 규칙) → 표기가 없으면 AI 주최는 추측이라 버림
  → 공모전 이름 속 기관(AI 보조 항목 `organization_in_title`, 이름에 실제로 있어야 함 / 'OO시장배'·'㈜OO'는 규칙)
  → 문의처 기관(`contact_organization`)에 '(문의처 기준)' 표시. 보조 항목 두 개는 결과에서 지움(화면에 안 나감).
- 추출 뒷정리 규칙(extractor.py): '미기재' 표현 통일(`_unify_not_stated`), 접수 기간에서 마감일 계산(`period_dates`,
  '26·연도 생략·해 넘김 처리), 시작일을 마감일로 적으면 바로잡기, http 없는 주소(`find_bare_domains`)도 관련 링크에 추가.

- Python 3.10 이상 필수. Streamlit Cloud는 Python 3.12.
- `.env`가 있으면 그 키를 우선 씀(`load_dotenv(override=True)`). Windows 환경 변수에 옛 `OPENAI_API_KEY`가 남아 있어도 무시됨.
- Secrets(배포): `OPENAI_API_KEY`, `OPENAI_MODEL`(선택), `APP_PASSWORD`(선택, 넣으면 비밀번호 아는 사람만 분석),
  `ANALYSIS_LIMIT_PER_HOUR`(선택, 기본 60 — 전체 방문자 합산), `APP_URL`(선택, 북마크 버튼이 여는 주소). 세션당 분석은 20회.
- 커밋하면 안 되는 것: `.env`, `.venv/`, `.streamlit/secrets.toml`, `saved_contests.json`, `*_debug.html` (`.gitignore`에 있음).

## 화면 구조 (app.py)

- **왼쪽 사이드바**(`render_sidebar`): 로고 / 내 보관함 메뉴(전체·마감 임박·지원 예정·지원 완료·마감, 앞에 상태 점) /
  분야 필터(`st.pills`) / 공고 찾기(`CONTEST_SITES` 종합 13곳 + `FIELD_SITES` 분야별 5곳: 이름·목록 주소·아이콘 주소·안내) /
  바닥 고정 도구(북마크 버튼 추가, 기기 이동·백업 — 둘 다 접혀 있을 때만 바닥 고정, 펼치면 스크롤).
  아이콘은 평소 무채색, 마우스를 올리면 원래 색 — **사용자가 좋아한 방식이라 유지**.
- **위 고정 입력 줄**(`render_toolbar`, key `toolbar_box`): 주소나 공고 글 붙여넣기 + 분석. 휴대폰에서는 붙여넣기 버튼(`paste_box`)도 보임.
- **가운데**: 공고를 열지 않았으면 `render_archive`(카드 그리드 `render_grid`/`render_card` 또는 캘린더 `render_calendar`),
  열었으면 `render_detail`(읽기 폭 860px `detail_wrap`: 돌아가기 → 제목·분야 태그 → 요약 카드 4개 → 3줄 요약 → 버튼 → 진행 상태 스위치 → AI 안내 → 항목별 정리).
- 보관함에 아무것도 없으면 `render_welcome`(사용법 3단계 + 샘플).
- 기타: `render_statusbar`(아래 상태줄), `sync_browser_storage`(SQLite 저장 + 브라우저 백업, 아래 '저장 구조'), `scroll_to_top_once`(화면 바뀔 때 맨 위로).
- 저장 기록 형식: `{id, url, title, saved_at, status(관심/지원 예정/지원 완료), info{...}}`. 불러올 때는 `normalize_record`로 형식 검사.
- 다른 기기로 옮기기: `create_transfer_code`/`read_transfer_code` — 서버 메모리에 10분만 보관하는 6자리 코드(로그인 없음).

## 저장 구조 (SQLite + 브라우저 백업)

- 주 저장소는 **SQLite**. Secrets/환경 변수에 `TURSO_DATABASE_URL`·`TURSO_AUTH_TOKEN`이 있으면 **Turso(SQLite 클라우드, `libsql` 패키지)**에, 없으면 파일(`data/auto_spec.db`, `AUTO_SPEC_DB`로 변경)에 저장. `storage.is_persistent()`로 확인. `data/`는 `.gitignore`.
- 웹은 여러 방문자가 파일 하나를 같이 쓰므로, 브라우저마다 무작위 uid(localStorage `auto-spec:uid`)를 만들어 방문자별로 저장.
- 저장 흐름: 목록이 바뀔 때마다 `save_to_database()`가 그 방문자의 목록을 한 번의 거래로 통째로 교체(`replace_records`).
- **Streamlit Cloud는 서버가 다시 시작·재배포되면 파일이 지워짐** → 같은 목록을 브라우저(localStorage `auto-spec:saved`)에도
  백업하고, 접속 시 SQLite → 브라우저 백업 순으로 불러와 합친 뒤 SQLite에 다시 저장(되살리기).
- 영구 보관이 꼭 필요하면 Supabase(PostgreSQL) 같은 외부 DB로 `storage.py`만 바꾸면 됨.

## 계정 (로그인은 선택)

- `storage.py`의 `accounts`(아이디, scrypt 해시+소금), `sessions`(로그인 유지 토큰의 SHA-256, 30일) 테이블.
  아이디는 영문 소문자·숫자·밑줄 4~20자, 비밀번호 8자 이상. 이메일 등 개인정보는 받지 않음.
- 로그인하면 목록 주인이 브라우저 번호 대신 `acct-아이디` → 여러 기기에서 같은 목록. 손님 때 목록은 로그인 시 계정으로 합쳐짐.
- 브라우저에는 토큰 원본만(localStorage `auto-spec:token`), 서버에는 해시만. 비밀번호 바꾸면 다른 기기 로그인은 모두 끊김.
- 화면: 사이드바 위 `render_profile`(로그인 / 내 계정), `render_login_page`(로그인·회원가입 탭),
  `render_account_page`(통계, 비밀번호 변경, 파일 받기, 로그아웃, 계정 삭제). `ss.page`가 "login"/"account".
- 이번 접속에서 로그인 5번 틀리면 더 시도 못 함(`MAX_LOGIN_FAILS`).
- 파일 SQLite만 쓰면 Streamlit Cloud 재시작 시 계정이 지워짐 → 그때만(`not storage.is_persistent()`) 가입·계정 화면에 "시범 운영" 안내를 띄움. Turso를 연결하면 안내가 사라짐.
  계정을 오래 유지하려면 외부 DB 연결이 필요(남은 일).

## 디자인 규칙

- 색은 `app.py` 맨 위 상수에서만 관리: 모노크롬 Zinc 단계(`TEXT #09090B`, `TEXT2`, `MUTED #71717A`, `FAINT`, `BORDER #E4E4E7` …),
  액션 색 `ACCENT #18181B`(딥 차콜). **기능 색은 둘만**: 빨강 `URGENT`(마감 임박), 초록 `DONE`(지원 완료). 본문 링크만 파란 `LINK`.
- 색 이력: 다크+민트 → 노션 흰 바탕+파랑 → 슬레이트 → **현재 모노크롬(2026-12-06, 사용자 요청)**.
- 요약 카드: 테두리 + 마감 임박이면 첫 칸만 빨간 틴트. 긴 값은 3줄까지, 마우스를 올리면 전체(title).
- 버튼 위계: 접수 페이지(검정 채움) > 공고 원문(진한 테두리) > 복사·수정 > 삭제(회색 글자, 올리면 빨강).
- 진행 상태: 회색 트랙 안 흰 알약(`status_switch`). 지원 완료가 선택되면 초록.

## 구현상 주의

- 카드 클릭은 `st.container(key="card_<id>")` 안 투명 `st.button`을 CSS로 카드 전체에 덮는 방식. 선택된 카드는 `cardsel_<id>`.
  Streamlit 1.68부터 `.stElementContainer`가 position: relative라 static으로 풀어야 함(안 그러면 16x0이 되어 클릭 안 됨).
- 사이드바 폭 고정은 `[data-collapsed="false"]`일 때만. 접히면 폭 0 → 본문이 왼쪽 끝까지 넓어짐(전에는 빈칸이 남았음).
- 사이드바 안 글 상자는 Streamlit 기본 `margin-bottom: -16px` 때문에 겹침 → 사이드바에서만 0으로.
- 진행 상태 스위치의 선택 표시는 `aria-checked="true"`로 찾음(Streamlit 버전이 바뀌면 확인).
- **Streamlit 버전을 올린 뒤에는** 카드 클릭, 사이드바 접기, 좁은 화면, 진행 상태 스위치, 북마크 버튼을 꼭 화면으로 확인할 것
  (AppTest로는 CSS가 확인되지 않음).
- 북마크 버튼·스크롤 이동처럼 자바스크립트가 필요한 HTML은 `st.iframe`(없으면 `components.html`)으로 그림.
- 사용자가 입력한 값을 HTML로 넣을 때는 항상 `esc()`(html.escape).
- 브라우저 저장소는 처음 읽기 전에는 쓰지 않음(빈 목록으로 덮어쓰기 방지).
- AI 오답: 필드 설명·`SYSTEM_PROMPT`로 1차, `_fix_contradictions` 규칙으로 2차, 화면 안내(`.ai-note`)로 3차. 새 모순 유형은 규칙 추가.
- 샘플(`SAMPLE`)은 가상 공고라 실제로 열리는 링크·실제 기관명을 넣지 않음.
- 사이트별 분석(2026-12-06 확인): 위비티·링커리어·요즘것들·캠퍼스픽·슥삭·슈퍼루키·올콘·씽유·콘테스트코리아·디자인정글은 바로 읽힘 /
  씽굿·티핑·대티즌·스펙토리·데이콘·해커블·Hola·K-Startup은 공고를 자바스크립트로 나중에 불러옴 → '느릴 수 있음' 배지.
  이런 페이지는 `parser.ScriptRenderedError`(또는 본문이 비면) → `fetcher.fetch_rendered_text`가 외부 읽기 서비스
  Jina Reader(`https://r.jina.ai/<주소>`)로 다시 읽음(10초 안팎, 무료 분당 약 20회, `JINA_API_KEY`로 한도 확대 가능).
  씽굿·데이콘·Hola는 실제로 확인, 나머지는 공고 주소를 못 구해 미확인. 실패하면 "공고 글을 붙여 넣으세요" 안내.
  내부 주소는 읽기 서비스에도 넘기지 않음. 라우드소싱은 의뢰형 디자인 마켓이라 일부러 뺌.
- 화면 문구는 모두 '~요' 말투. 방문자에게 보이는 오류는 방문자가 할 수 있는 행동만 안내(키·Secrets 같은 관리자 일은 "관리자에게 알려 주세요").
- 분야(`category`)는 `extractor.CATEGORIES` 목록 안에서만. AI가 사이트 분류명을 넣으면 `_normalize_category`가 목록으로 옮김.
- 예시 공고는 시간이 지나면 마감됨 → 가끔 새 공고로 다시 만들기: 열린 IT 공고 주소 몇 개를 `fetch_html → parse_html →
  extract_info`로 분석해 `examples/it_contests.json`에 같은 형식(`example: true`, `source`)으로 저장. AI가 틀린 값은 손으로 고쳐도 됨.

## 지금까지 진행 상황 (2026-12-06 기준)

1. tkinter 데스크톱 앱(`ui.py`) → Streamlit `app.py`로 웹 배포, 팀원 협업자 초대 완료
2. 공개 전 정비: 내부 주소 차단, 불러오기 형식 검사, AI 결과 재사용 + 사용량 제한, 브라우저 자동 저장, 포스터 이미지 분석,
   중간 인증서 보완(올콘 등), 씽굿 같은 사이트 안내, AI 오답 규칙, Streamlit 버전 고정, 자동 테스트 + GitHub Actions
3. 쓰기 편하게: 북마크 버튼(`?url=` 자동 분석), 휴대폰 붙여넣기 버튼, 공유 글에서 주소 자동 추출, 공고 글 직접 붙여넣기,
   10분 코드로 다른 기기 옮기기
4. 화면 전면 개편: 사이드바 보관함 메뉴 + 공고 찾기(종합 13 + 분야별 5), 고정 입력 줄, 카드 그리드·캘린더, 진행 상태,
   3줄 요약·분야 태그, 모노크롬 디자인, 예시 IT 공고 10개
5. 실제 공고로 확인: 위비티 공고 분석·저장·새로고침 유지, 포스터 이미지 읽기(대호상 단편영화 공모전)

- 2026-12-08 교수 관점 AI 평가(60점) 지적 수정:
  - 보안: 브라우저 uid는 `storage.valid_guest_id`(UUID/32hex)만 인정 → 'acct-아이디'로 남의 목록 읽기·덮어쓰기 차단.
    로그인 실패는 `login_failures` 테이블(아이디당 15분 10회), 옮기기 코드는 서버 전체 10분 60회 실패 시 잠금.
  - 마감일: 프롬프트에 오늘 날짜, `check_deadline_year` — 원문에 없는 연도면 오늘 기준 가까운 날짜로 바꾸고 '추정' 안내.
  - 입력 칸: `extractor.classify_input` — 링크가 든 긴 공고 글은 글 자체를 분석, 짧은 글·주소 오타는 각각 다른 안내.
  - Jina Reader 사용 시 진행 문구로 고지, README에 역할(빈칸)·AI 코딩 도구·외부 서비스·정확도 한계 정리.
- 2026-12-08 2차 평가(72점) 지적 수정: AI가 공고 이름에서 고른 주최는 '(공모전 이름 기준)' 표시(시장배·㈜는 규칙이라 그대로),
  연도 확인은 제목·접수/마감 문장에서만(전화번호·지난 수상작 숫자 무시), 포스터 경로에도 적용,
  오류는 입력칸 아래 st.error로 한 번 더(`status_fresh`), 휴대폰 상태 줄 줄바꿈, 'Press Enter to submit form' 숨김.
  - 남은 지적(시간 되면): 남의 아이디 잠금 악용(지연 방식으로), '공식 홈페이지'는 표시된 줄에서만, 추정 안내를 마감일 옆에,
    요약에 원문에 없는 말, 수정 화면 오류 위치, 공용 PC 손님 목록 합쳐짐, 회원가입 횟수 제한
  - 남은 지적(시간 되면): DNS 재바인딩, 여러 줄 입력칸, 카드 상금 잘림, 접수/활동 기간 구분, app.py 분리, 평가셋 분리.
- 2026-12-08 3차 평가(71점) 지적 수정: 입력칸을 st.text_area로(한 줄 입력칸이 줄바꿈을 지워 연도 확인이 실패했음),
  연도 확인은 월·일 바로 앞 30자·같은 문장 안 또는 제목 줄에서만(`_year_written_near_date`), 포스터는 페이지 제목만 근거,
  주최 추정에서 공모전 사이트 이름 제외(`SITE_NAMES`), 요약의 외국 글자·소제목 나열 제거(`_clean_summary`),
  classify_input을 extractor로 이동, 오류 문구의 https:// 자동 링크 방지, 휴대폰 오류 중복 줄임, eval `--holdout` 추가.
- 2026-12-08 4차 평가(77점) 지적 수정: 링커리어 공고 아래 방문자 글(질문·팀원 모집·자소서)을 본문에서 자름
  (parser `SITE_AREA_START`, 본문을 고른 '뒤'에 잘라야 함 — 고르기 전에 자르면 엉뚱한 영역이 뽑힘),
  연도는 '날짜 표기의 일부'일 때만 인정(`_DATE_GAP`: 연도와 날짜 사이에 날짜·요일·시간 글자만),
  요약의 万·億·千은 지우지 않고 만·억·천으로, 소제목 판별을 단어 목록 조합으로 넓힘,
  주소 한 줄이면 Enter로 분석(components/clipboard에서 Enter→Ctrl+Enter, 공고 글은 줄바꿈 유지),
  eval 보고서에 측정한 공고 번호와 holdout에서 뺀 공고 번호를 남김.
- 2026-12-08 5차 평가(80점) 지적 수정: 본문 자르기는 사이트 전용 문구로만('Q&A'·'댓글' 소제목은 공고 안 FAQ일 수 있음),
  '개인 또는 팀' 원문 반영(`fix_participation_type`), 연도 확인에 `title` 인자(붙여 넣은 글은 첫 줄이 제목, 단 한 줄짜리 글은 제외),
  지난 대회 일정 줄(`_PAST_EVENT`)의 연도 무시, 링커리어 `h2.organization-name`을 '주최:' 줄로(본문에 주최 없을 때만),
  링커리어 광고 링크 제거, PC 오류 중복(`error_inline`), 지원 완료는 마감 임박에서 제외, eval 보고서에 측정 커밋 기록.
  최신 holdout(edd6fab): 본문만 64%, 페이지 전체 98% — README 수치. 코드를 고치면 다시 재서 README를 갱신할 것.

## 남은 일 / 알려진 문제

- [ ] Streamlit Cloud Secrets의 `OPENAI_API_KEY`를 새 키로 바꾸기(2026-12-06 로컬 키 교체함), `APP_PASSWORD` 여부 결정
- [ ] 휴대폰 실제 기기에서 붙여넣기 버튼 확인 (에뮬레이션으로만 확인함. 첫 사용 때 '붙여넣기 허용'을 물을 수 있음)
- [x] 계정·목록을 서버 재시작 뒤에도 유지 — Turso 연결 코드 완료 (Streamlit Secrets에 TURSO 주소·토큰을 넣어야 실제 적용)
- [ ] 공모전 사이트 목록을 앱 안으로 가져오기(사이트별 이용약관·robots.txt 확인 후) — 아이디어 단계
- [ ] 채용·대외활동 공고까지 확장 (현재 스키마 `ContestInfo`는 공모전 전용)
- [ ] 다크 모드 (지금은 라이트만)
- 소유자의 옛 로컬 폴더(opportunity_scraper)는 git 저장소가 아님 → 이 저장소를 clone한 폴더에서 작업

## 협업 규칙

- 작업 시작 전 항상 `git pull`. UI가 `app.py` 한 파일에 몰려 있어서 동시에 고치면 충돌 → 작업 전 팀원과 공유
- push 전에 `python -m pytest` 통과 + 큰 화면 변경은 로컬에서 `streamlit run app.py`로 확인
- 커밋 메시지는 한국어로 무엇을 바꿨는지 한 줄 요약 + 필요하면 bullet
