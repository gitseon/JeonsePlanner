"""Tool 레지스트리: 에이전트가 쓰는 Tool 목록(catalog)과 이름으로 실행(run_tool).

`python -m app.tools.registry` 로 카탈로그와 Tool별 호출 예를 출력한다(키가 없으면 INVALID_KEY 가 출력된다).
"""
import json
import sys

from app.tools.base import ErrorCode, Tool, fail
from app.tools.ecos import ECOS_TOOL
from app.tools.finlife import FINLIFE_TOOL
from app.tools.molit import MOLIT_TOOL
from app.tools.regulation import REGULATION_TOOL

TOOLS: dict[str, Tool] = {t.name: t for t in (MOLIT_TOOL, FINLIFE_TOOL, ECOS_TOOL, REGULATION_TOOL)}


def catalog() -> list[dict]:
    """모델에 보여 줄 Tool 목록. 함수·종류 같은 내부 값은 싣지 않는다."""
    return [{"name": t.name, "description": t.description, "parameters": t.parameters} for t in TOOLS.values()]


def run_tool(name: str, args: dict | None = None) -> dict:
    """이름으로 Tool 을 실행한다. 없는 이름·잘못된 인자는 BAD_ARGUMENT. 예외를 던지지 않는다."""
    tool = TOOLS.get(name) if isinstance(name, str) else None
    if tool is None:
        return fail(ErrorCode.BAD_ARGUMENT, f"알 수 없는 Tool입니다: {name!r}. 사용 가능: {', '.join(TOOLS)}")
    if args is None:
        args = {}
    if not isinstance(args, dict):
        return fail(ErrorCode.BAD_ARGUMENT, "Tool 인자는 객체(dict)여야 합니다.")
    return tool.run(**args)


def _show(label: str, result: dict) -> None:
    text = json.dumps(result, ensure_ascii=False)
    print(f"  {label}: {text if len(text) <= 300 else text[:300] + ' …'}")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")      # Windows 콘솔에서도 한글이 깨지지 않게
    print("== catalog ==")
    for c in catalog():
        print(f"- {c['name']}: {c['description']}")
        print(f"  parameters: {json.dumps(c['parameters'], ensure_ascii=False)}")
    print("== sample calls (키가 없으면 정상 호출은 INVALID_KEY) ==")
    samples = [
        ("search_jeonse_deals", {"gu": "마포구", "months": 1}, {"gu": "판교구"}),
        ("get_jeonse_loan_products", {"fin_group": "bank"}, {"fin_group": "저축은행"}),
        ("get_base_rate", {"months": 3}, {"months": 0}),
        ("search_regulations", None, {"question": ""}),    # 정상 호출은 임베딩 API 를 부르므로 예시에서 뺀다
    ]
    for name, good, bad in samples:
        print(name)
        if good is not None:
            _show(f"정상 {good}", run_tool(name, good))
        _show(f"잘못된 입력 {bad}", run_tool(name, bad))
    print("unknown")
    _show("run_tool('nope')", run_tool("nope", {}))


if __name__ == "__main__":
    main()
