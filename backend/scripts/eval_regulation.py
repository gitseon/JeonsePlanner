"""규정 검색(search_regulations)의 적중률을 질문 목록으로 잰다. 실제 색인과 GMS 임베딩을 쓰므로 키가 필요하다.

실행(backend 에서):
    python scripts/eval_regulation.py                 # 요약과 질문별 결과
    python scripts/eval_regulation.py --k 6 --out result.json

적중: 근거 제목에 질문의 expected_any 문자열 중 하나가 들어 있으면 적중(법령 단위의 느슨한 기준이다).
핵심어 포함: 근거 본문에 must_contain_any 의 핵심어가 하나라도 들어 있으면 포함(조문 내용까지 보는 더 엄격한 기준이다).
비범위 질문(out_of_scope)은 점수에 넣지 않고 어떤 근거가 나오는지만 보여 준다.
키 값·근거 본문은 출력하지 않는다(제목과 조문 번호만).
"""
import argparse
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.config import get_settings  # noqa: E402
from app.tools.regulation import DEFAULT_K, search_regulations  # noqa: E402

QUESTIONS = Path(__file__).with_name("regulation_questions.json")


def evaluate(question: dict, k: int) -> dict:
    result = search_regulations(question["q"], k)
    if not result["ok"]:
        return {"q": question["q"], "ok": False, "error": result["error"]["code"], "hit": False}
    data = result["data"]
    titles = [s["title"] for s in data["sources"]]
    expected = question.get("expected_any", [])
    hit = any(any(e in t for e in expected) for t in titles) if expected else None
    terms = question.get("must_contain_any", [])
    term_hit = any(any(w in s["text"] for w in terms) for s in data["sources"]) if terms else None
    return {"q": question["q"], "ok": True, "coverage": data["coverage"], "hit": hit, "term_hit": term_hit,
            "titles": titles, "articles": [s.get("articles", "") for s in data["sources"]]}


def main() -> int:
    parser = argparse.ArgumentParser(description="규정 검색 적중률 평가")
    parser.add_argument("--k", type=int, default=DEFAULT_K)
    parser.add_argument("--out", help="결과를 JSON 으로 저장할 경로")
    args = parser.parse_args()

    if not get_settings().gms_key:
        print("GMS_KEY 가 없어 질문을 임베딩할 수 없습니다. backend/.env 를 확인하세요.")
        return 1
    questions = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    covered = [evaluate(q, args.k) for q in questions["covered"]]
    out_of_scope = [evaluate(q, args.k) for q in questions["out_of_scope"]]

    for n, r in enumerate(covered, 1):
        if r["ok"]:
            mark = ("적중" if r.get("hit") else "빗나감") + "·핵심어" + ("O" if r.get("term_hit") else "X")
        else:
            mark = "오류 " + r.get("error", "")
        titles = ", ".join(dict.fromkeys(t.split(" (")[0] for t in r.get("titles", []))) or "-"
        print(f"{n:2}. [{mark}] ({r.get('coverage', '-')}) {r['q'][:34]} → {titles[:70]}")
    hits = sum(1 for r in covered if r.get("hit"))
    term_hits = sum(1 for r in covered if r.get("term_hit"))
    full = sum(1 for r in covered if r.get("coverage") == "full")
    print(f"\n적중 {hits}/{len(covered)} | 핵심어 포함 {term_hits}/{len(covered)} | 본문 근거(full) {full}/{len(covered)} | k={args.k}")
    print("\n비범위 질문(점수 제외):")
    for r in out_of_scope:
        titles = ", ".join(dict.fromkeys(t.split(" (")[0] for t in r.get("titles", []))) or "-"
        print(f"  ({r.get('coverage', '-')}) {r['q'][:34]} → {titles[:70]}")

    if args.out:
        Path(args.out).write_text(json.dumps({"k": args.k, "hits": hits, "term_hits": term_hits, "covered": covered, "out_of_scope": out_of_scope},
                                             ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n저장: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
