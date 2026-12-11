"""AI 추출 정확도 측정 (위비티 공고 기준).

위비티 상세 페이지 위쪽의 정리된 칸(주최/주관, 접수기간, 1등 상금, 홈페이지)을 '정답'으로 두고,
AI에는 그 칸을 뺀 본문만 넘겨서 같은 값을 찾아내는지 비교합니다.
(정리된 칸이 없는 다른 사이트·붙여 넣은 글과 같은 조건)

실행:  python eval/eval_wevity.py [공고 수, 기본 15] [--real] [--holdout]
       --holdout: 지금까지 한 번도 측정하지 않은 공고(목록 2~4쪽)로 평가
       --real: 정리 칸을 지우지 않고 실제 사이트와 똑같이 페이지 전체를 AI에 전달 (실제 사용 정확도)
결과:  eval/results/ 에 날짜별 마크다운 보고서 (OpenAI API 요금이 조금 듭니다)
"""
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bs4 import BeautifulSoup  # noqa: E402

import extractor  # noqa: E402
import fetcher  # noqa: E402
import parser as page_parser  # noqa: E402

NOT_STATED = extractor.NOT_STATED
BASE = "https://www.wevity.com/"
# 여러 분야에서 고루 뽑기: IT/웹, 기획/아이디어, 과학/공학, 광고/마케팅, 디자인
CATEGORY_IDS = [20, 1, 21, 2, 4]
RESULT_DIR = Path(__file__).resolve().parent / "results"


# ---------- 공고 모으기 ----------
def used_notice_ids() -> set[str]:
    """지금까지 측정한 모든 공고 번호.

    holdout 결과도 틀린 항목을 보고 규칙을 고치면(12-11 주최 규칙) 더는 '처음 보는 공고'가 아니라서 함께 뺍니다.
    결과 JSON은 저장소에 올리지 않으므로, 보고서(.md)의 '측정한 공고' 목록에서도 번호를 읽습니다.
    """
    ids = set()
    for path in RESULT_DIR.glob("*.json"):
        ids |= {m for r in json.loads(path.read_text(encoding="utf-8")) for m in re.findall(r"ix=(\d+)", r["url"])}
    for path in RESULT_DIR.glob("*.md"):
        ids |= set(re.findall(r"^- (\d{5,}) ·", path.read_text(encoding="utf-8"), re.MULTILINE))
        ids |= {n for line in re.findall(r"^\d{5,}(?:, \d{5,})*$", path.read_text(encoding="utf-8"), re.MULTILINE)
                for n in line.split(", ")}
    return ids


def collect_urls(count: int, holdout: bool = False) -> list[str]:
    # --holdout: 규칙을 고칠 때 쓴 공고(지난 측정 기록에 있는 공고 번호)는 빼고, 목록 2~4쪽에서 처음 보는 공고만 고름
    used = used_notice_ids() if holdout else set()
    per_category = []
    for cidx in CATEGORY_IDS:
        bucket = []
        for page in ([2, 3, 4] if holdout else [1]):
            html = fetcher.fetch_html(f"{BASE}?c=find&s=1&gub=1&cidx={cidx}&gp={page}")
            soup = BeautifulSoup(html, "html.parser")
            bucket += [BASE + a["href"].lstrip("/") for a in soup.select("a[href*='gbn=view']")]
        per_category.append([u for u in dict.fromkeys(bucket) if re.search(r"ix=(\d+)", u).group(1) not in used])
    urls, seen = [], set()
    while len(urls) < count and any(per_category):  # 분야를 번갈아 가며 한 개씩
        for bucket in per_category:
            if bucket and len(urls) < count:
                url = bucket.pop(0)
                key = re.search(r"ix=(\d+)", url).group(1)
                if key not in seen:
                    seen.add(key)
                    urls.append(url)
    return urls


def read_answer_box(soup: BeautifulSoup) -> dict[str, str]:
    box = soup.select_one(".cd-info-list")
    answer = {}
    for li in box.select("li") if box else []:
        tit = li.select_one(".tit")
        if not tit:
            continue
        label = tit.get_text(strip=True)
        tit.extract()
        dday = li.select_one(".cil-dday")
        if dday:
            dday.extract()
        answer[label] = li.get_text(" ", strip=True)
    return answer


# ---------- 비교 규칙 ----------
def _norm(text: str) -> str:
    text = re.sub(r"\(주\)|㈜|주식회사|\(재\)|\(사\)|사단법인|재단법인|주최\s*:|주관\s*:|\(문의처 기준\)|\(공모전 이름 기준\)", "", text or "")
    return re.sub(r"[\s()（）\[\]·,./:-]", "", text).lower()


def money_values(text: str) -> set[int]:
    """'150만원', '1,500,000원', '1억 2천만원', '300만 원' → 원 단위 숫자들."""
    units = {"억": 100_000_000, "천만": 10_000_000, "백만": 1_000_000, "만": 10_000, "천": 1_000, "": 1}
    values = set()
    text = (text or "").replace(",", "")
    # '1억 5천만원'처럼 단위가 이어진 덩어리를 통째로 잡아 더함
    for chunk in re.finditer(r"(?:\d+(?:\.\d+)?\s*(?:억|천만|백만|만|천)?\s*)+원", text):
        total = sum(float(num) * units[unit]
                    for num, unit in re.findall(r"(\d+(?:\.\d+)?)\s*(억|천만|백만|만|천)?", chunk.group()))
        if total:
            values.add(int(total))
    return values


def _host_norm(text: str) -> str:
    """기관 이름 비교용: 끝의 '외'·'등'을 떼고, '전남대학교'와 '전남대'처럼 줄여 쓴 이름을 같게 봄 (12-11 채점 보완)."""
    text = re.sub(r"\s*(?:외|등)(?:\s*\d+\s*(?:곳|개\s*기관))?\s*$", "", text.strip())
    return _norm(text).replace("대학교", "대")


def host_parts(answer: str) -> list[str]:
    return [p for p in re.split(r"[,/·|]", answer or "") if _host_norm(p)]


def check_host(answer: str, ai: str) -> bool | None:
    if not answer:
        return None
    ai_n = _host_norm(ai)
    return any(_host_norm(p) in ai_n or ai_n in _host_norm(p) for p in host_parts(answer)) if ai != NOT_STATED else False


def check_deadline(answer: str, ai: str) -> bool | None:
    dates = re.findall(r"\d{4}-\d{2}-\d{2}", answer or "")
    return (ai == dates[-1]) if dates else None


def check_prize(answer: str, ai: str) -> bool | None:
    want = money_values(answer)
    if not want:
        return None
    return bool(want & money_values(ai))


def check_homepage(answer: str, ai_home: str, ai_links: str) -> bool | None:
    urls = extractor.find_urls(answer or "")
    if not urls:
        return None
    host = urlparse(urls[0]).netloc.lower().removeprefix("www.")
    if not host or "wevity" in host:
        return None
    return host in (ai_home + "\n" + ai_links).lower()


# ---------- 실행 ----------
def evaluate(url: str, real: bool = False) -> dict:
    html = fetcher.fetch_html(url)
    answer = read_answer_box(BeautifulSoup(html, "html.parser"))  # 정답 읽기는 따로 (읽으면서 칸 글자를 지우기 때문)
    soup = BeautifulSoup(html, "html.parser")
    box = soup.select_one(".cd-info-list")
    if box and not real:
        box.decompose()  # 정답 칸을 지우고 본문만 AI에 전달
    title, body = page_parser.parse_html(str(soup), url)[:2]
    started = time.time()
    info = extractor.extract_info(title, body, url)
    seconds = time.time() - started
    checks = {
        "주최": check_host(answer.get("주최/주관", ""), info["hosting_organization"]),
        "마감일": check_deadline(answer.get("접수기간", ""), info["deadline"]),
        "1등 상금": check_prize(answer.get("1등 상금", ""), info["prize_details"]),
        "홈페이지": check_homepage(answer.get("홈페이지", ""), info["official_homepage"], info["related_links"]),
    }
    # 정답 값이 본문에 아예 없으면 AI가 맞힐 수 없으므로 따로 표시
    in_body = {
        "주최": bool(answer.get("주최/주관")) and any(_host_norm(p) in _host_norm(body) for p in host_parts(answer["주최/주관"])),
        "마감일": bool(re.findall(r"\d{4}-\d{2}-\d{2}", answer.get("접수기간", ""))),
        "1등 상금": bool(money_values(answer.get("1등 상금", "")) & money_values(body)),
        # 이메일 주소(@도메인)에만 나온 경우는 홈페이지가 본문에 있는 것으로 치지 않음
        "홈페이지": any(re.search(r"(?<![@\w.])" + re.escape(urlparse(u).netloc.lower().removeprefix("www.")), body.lower())
                     for u in extractor.find_urls(answer.get("홈페이지", "")) if urlparse(u).netloc),
    }
    return {"url": url, "title": title, "answer": answer, "info": info, "checks": checks,
            "in_body": in_body, "seconds": round(seconds, 1)}


def evidence_section(results: list[dict]) -> list[str]:
    """원문 근거 확인이 틀린 답을 얼마나 걸러 내는지: 틀린 답에 '확인 필요'가 붙어야 쓸모가 있음."""
    lines = ["", "## 원문 근거 확인 (앱의 '확인 필요' 표시)", "",
             "| 항목 | 맞은 답 중 근거 확인됨 | 틀린 답 중 '확인 필요'로 걸러짐 |", "|---|---|---|"]
    for field, key in [("마감일", "deadline"), ("1등 상금", "prize_details")]:
        rows = [r for r in results if r["checks"][field] is not None
                and key in (r["info"].get("evidence") or {})]  # 미기재로 둔 답은 근거 표시 대상이 아님
        right = [r for r in rows if r["checks"][field]]
        wrong = [r for r in rows if not r["checks"][field]]
        right_ok = sum(1 for r in right if r["info"]["evidence"][key])
        wrong_flag = sum(1 for r in wrong if not r["info"]["evidence"][key])
        lines.append(f"| {field} | {right_ok}/{len(right)} | {wrong_flag}/{len(wrong)} |")
    return lines


def notice_list_section(results: list[dict], holdout: bool) -> list[str]:
    """보고서 끝에 측정한 공고 목록(과 holdout이면 뺀 공고 번호)을 남겨 저장소만 보고도 확인할 수 있게 합니다.

    결과 JSON은 크기·저작권 때문에 저장소에 올리지 않으므로, 어떤 공고로 쟀는지는 이 목록이 근거입니다.
    """
    lines = ["", "## 측정한 공고 (위비티 공고 번호 ix)", ""]
    for r in results:
        ix = re.search(r"ix=(\d+)", r["url"])
        lines.append(f"- {ix.group(1) if ix else r['url']} · {r['title'][:50]}")
    if holdout:
        used = sorted(used_notice_ids(), key=int)
        measured = {m for r in results for m in re.findall(r"ix=(\d+)", r["url"])}
        lines += ["", f"## 뺀 공고: 규칙을 고칠 때 쓴 공고 {len(used)}개 (겹침 {len(measured & set(used))}개)", "",
                  ", ".join(used)]
    return lines


def main() -> None:
    real = "--real" in sys.argv
    holdout = "--holdout" in sys.argv
    numbers = [a for a in sys.argv[1:] if a.isdigit()]
    count = int(numbers[0]) if numbers else 15
    urls = collect_urls(count, holdout)
    results = []
    for i, url in enumerate(urls, 1):
        try:
            results.append(evaluate(url, real))
            r = results[-1]
            print(f"[{i}/{len(urls)}] {r['title'][:40]} {r['checks']}", flush=True)
        except Exception as error:  # 한 공고가 실패해도 나머지는 계속
            print(f"[{i}/{len(urls)}] 실패 {url}: {type(error).__name__} {error}", flush=True)

    RESULT_DIR.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M") + ("-real" if real else "") + ("-holdout" if holdout else "")
    (RESULT_DIR / f"{stamp}.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

    mode = "실제 사용 조건: 페이지 전체" if real else "어려운 조건: 정리 칸을 지운 본문만"
    mode += ", 처음 보는 공고(목록 2~4쪽)" if holdout else ", 규칙 수정에 쓴 공고(목록 1쪽)"
    # 어느 코드로 쟀는지 남김 (규칙을 고친 뒤에도 옛 수치를 쓰는 일이 없게)
    import subprocess
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                            cwd=Path(__file__).resolve().parent.parent).stdout.strip() or "알 수 없음"
    lines = [f"# AI 추출 정확도 ({stamp}, 공고 {len(results)}개, {mode})", "",
             f"측정한 코드: 커밋 `{commit}`", "",
             "| 항목 | 맞음 | 비교 가능 | 정확도 | 본문에 정답이 있었던 경우 정확도 |", "|---|---|---|---|---|"]
    total_ok = total_n = 0
    for field in ["주최", "마감일", "1등 상금", "홈페이지"]:
        rows = [r for r in results if r["checks"][field] is not None]
        ok = sum(r["checks"][field] for r in rows)
        fair = [r for r in rows if r["in_body"][field]]
        fair_ok = sum(r["checks"][field] for r in fair)
        total_ok, total_n = total_ok + ok, total_n + len(rows)
        pct = f"{ok / len(rows):.0%}" if rows else "-"
        fair_pct = f"{fair_ok}/{len(fair)} ({fair_ok / len(fair):.0%})" if fair else "-"
        lines.append(f"| {field} | {ok} | {len(rows)} | {pct} | {fair_pct} |")
    # 틀린 것 중 '미기재'(모름)와 '다른 값'(잘못 채움)을 나눠 셈 — 잘못 채운 값이 더 위험
    field_key = {"주최": "hosting_organization", "마감일": "deadline", "1등 상금": "prize_details", "홈페이지": "official_homepage"}
    wrong = [(r, f) for r in results for f, ok in r["checks"].items() if ok is False]
    filled_wrong = sum(1 for r, f in wrong if r["info"][field_key[f]] != NOT_STATED)
    lines += ["", f"**전체 {total_ok}/{total_n} ({total_ok / max(total_n, 1):.0%})**",
              f"틀린 {len(wrong)}개 중 미기재로 둔 것 {len(wrong) - filled_wrong}개, 다른 값을 적은 것 {filled_wrong}개", "",
              "## 틀린 항목", ""]
    keys = {"주최": ("주최/주관", "hosting_organization"), "마감일": ("접수기간", "deadline"),
            "1등 상금": ("1등 상금", "prize_details"), "홈페이지": ("홈페이지", "official_homepage")}
    for r in results:
        for field, ok in r["checks"].items():
            if ok is False:
                a_key, i_key = keys[field]
                ai_value = r["info"][i_key].replace("\n", " / ")[:150]
                lines.append(f"- **{r['title'][:45]}** · {field} (본문에 정답 {'있음' if r['in_body'][field] else '없음'})  \n"
                             f"  정답: `{r['answer'].get(a_key, '')}` → AI: `{ai_value}`")
    lines += evidence_section(results)
    lines += notice_list_section(results, holdout)
    report = RESULT_DIR / f"{stamp}.md"
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[:11]))
    print(f"\n보고서: {report}")


if __name__ == "__main__":
    main()
