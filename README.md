# auto-spec

공모전 공고 URL을 넣거나 공고 글을 붙여 넣으면 AI가 공고 내용을 항목별로 정리해 주는 웹 서비스입니다.
참가 자격, 접수 기간과 마감일(D-day), 시상 내역, 제출 서류, 접수 링크를 한눈에 보고, 보관함·캘린더로 마감을 관리할 수 있습니다.

- 배포 주소: https://auto-spec-soyeon.streamlit.app
- 과목: AI플랫폼구축 · 팀 BLINK3

## 팀원과 역할

| 이름 | 역할 |
|---|---|
| 김소연 | [역할을 적어 주세요 — 예: 기획, 개발(분석·저장·배포), 정확도 측정] |
| 김예인 | [역할을 적어 주세요 — 예: 화면 디자인, 발표 자료, 테스트용 공고 수집] |

## 동작 방식

1. `fetcher.py`: 공고 페이지에 접속해 HTML을 가져옵니다 (한글 인코딩, 403 차단, 내부망 주소 차단).
2. `parser.py`: HTML에서 메뉴·광고를 걷어내고 공고 본문만 골라냅니다.
3. `extractor.py`: OpenAI API(구조화된 출력)로 본문에서 공모전 정보를 뽑고, 규칙으로 결과를 다시 점검합니다
   (마감일 연도 확인, 본문에 적힌 주최 우선, '미기재' 통일 등).
4. `storage.py`: 저장 목록과 계정을 SQLite에 저장합니다 (배포 시 SQLite 호환 클라우드 DB인 Turso).
5. 화면: `app.py` (Streamlit 웹). `ui.py`(데스크톱), `main.py`(터미널)는 초기 버전입니다.

## AI 정확도 (`eval/eval_wevity.py`)

규칙을 고칠 때 한 번도 쓰지 않은 위비티 공고 15개(목록 2~4쪽, `--holdout`)로 잰 결과입니다.
측정한 공고 번호와 뺀 공고 번호는 `eval/results/*-holdout.md` 끝에 있습니다.
정답은 위비티가 공고 옆에 정리해 둔 칸(주최·접수 기간·1등 상금·홈페이지)이며, 공고에 해당 값이 있는 것만 셉니다.

| 항목 | 정리 칸을 뺀 본문만 (어려운 조건) | 페이지 전체 (실제 위비티 사용) |
|---|---|---|
| 주최 | 7/15 (47%) | 15/15 (100%) |
| 마감일 | 14/15 (93%) | 15/15 (100%) |
| 1등 상금 | 10/11 (91%) | 10/11 (91%) |
| 홈페이지 | 2/12 (17%) | 12/12 (100%) |
| **전체** | **33/53 (62%)** | **52/53 (98%)** |

- 어려운 조건에서 틀린 20개 중 16개는 값을 지어내지 않고 '미기재'로 둔 경우입니다.
  본문에 주최·홈페이지가 아예 적혀 있지 않은 공고가 많기 때문입니다.
- 페이지 전체 조건은 정답이 페이지에 그대로 있어 쉬운 조건입니다. 위비티 외 사이트는 두 조건 사이일 것으로 봅니다.
- 개발용 공고 15개(규칙 수정에 사용)로는 본문만 조건에서 67~76%였습니다. 처음 보는 공고에서 낮게 나온 62%가 더 정직한 수치입니다.

한계: 표본이 15개로 작고 위비티 한 곳만 측정했으며, 참가 자격·제출 서류·요약은 측정 항목에 없습니다.
AI 결과는 틀릴 수 있어 화면마다 원문 확인 안내와 원문 링크를 둡니다.

## 외부 서비스와 출처

| 서비스 | 쓰는 곳 | 사용자 데이터 |
|---|---|---|
| OpenAI API (gpt-4o-mini) | 공고 내용 정리 | 공고 본문(또는 포스터 이미지)이 전송됨 |
| Jina Reader (`r.jina.ai`) | 자바스크립트로 그리는 사이트(씽굿·데이콘 등)를 다시 읽을 때만 | 공고 주소가 전송됨 (분석 중 화면에 안내) |
| Turso | 계정·저장 목록 보관 (배포 버전) | 아이디, 비밀번호 해시, 저장한 공고 |
| Streamlit Community Cloud | 웹 배포 | — |
| 위비티 등 공모전 사이트 | 예시 공고 10개(`examples/it_contests.json`), 공고 바로가기 | 각 공고의 저작권은 주최 측과 원 사이트에 있음 |

라이브러리: Streamlit, requests, BeautifulSoup4, OpenAI Python SDK, Pydantic, python-dotenv, truststore, cryptography, libsql, pytest

### AI 코딩 도구 사용

개발 과정에서 AI 코딩 도구(Anthropic Claude Code)를 사용했습니다. 코드 작성·수정, 테스트 작성, 정확도 측정 스크립트,
문구 검토에 활용했고, 기능 기획·화면 방향·확인과 최종 판단은 팀이 했습니다. 작업 기록은 `CLAUDE.md`에 있습니다.

## 보안

- API 키는 `.env`(로컬)와 Streamlit Secrets(배포)에만 두고 저장소에 올리지 않습니다.
- 비밀번호는 scrypt + 사람마다 다른 salt로 저장하고, 로그인 유지 토큰은 해시만 저장합니다.
- 로그인 실패는 서버에 기록해 아이디당 15분에 10번까지만 허용합니다.
- 브라우저가 보내는 식별 번호는 무작위 번호 형식만 인정해 다른 계정의 목록에 접근할 수 없습니다.
- 공고 주소를 열 때 내부망·클라우드 메타데이터 주소는 리다이렉트까지 매번 검사해 막습니다.

## 로컬 실행

```bash
pip install -r requirements-dev.txt
# .env.example을 .env로 복사하고 OPENAI_API_KEY 입력
streamlit run app.py
python -m pytest              # 테스트 (API 요금 없음)
```

## 배포 (Streamlit Community Cloud)

앱 설정의 Secrets에 다음을 등록합니다. 형식은 `.streamlit/secrets.toml.example`을 참고하세요.

```toml
OPENAI_API_KEY = "sk-..."
OPENAI_MODEL = "gpt-4o-mini"
TURSO_DATABASE_URL = "libsql://..."   # 선택: 없으면 SQLite 파일 (재시작 시 초기화)
TURSO_AUTH_TOKEN = "..."
APP_PASSWORD = "선택 사항"
```

## 기술 스택

Python 3.12 · Streamlit · OpenAI API(구조화된 출력) · BeautifulSoup · SQLite/Turso · pytest · GitHub Actions
