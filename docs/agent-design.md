# Agent 설계 — 메인 Agent 루프

`backend/app/agent/graph.py`의 LangGraph 그래프다. 아래 다이어그램은 `build_graph(...).get_graph().draw_mermaid()` 출력을 그대로 붙였다(점선은 조건 분기).

- `analyze` 뒤: `other` 또는 되물을 조건이 있으면 `respond`, `regulation`이면 `rag`(Task 11 전까지 안내 문구), 그 밖에는 `plan`.
- `execute` 뒤: 실거래·대출 상품 Tool이 키 오류·외부 오류로 데이터를 하나도 못 받으면 재계획 없이 `respond`(`TOOL_UNAVAILABLE`).
- `judge` 뒤: 적합 후보가 있으면 `respond`, 없으면 `MAX_REPLAN`(3)까지 `plan`으로 돌아가 탐색을 넓히고(기간 확대 → 인접 구 → 보험), 상한에 이르면 `REPLAN_LIMIT`로 `respond`.

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	analyze(analyze)
	plan(plan)
	execute(execute)
	judge(judge)
	rag(rag)
	respond(respond)
	__end__([<p>__end__</p>]):::last
	__start__ --> analyze;
	analyze -.-> plan;
	analyze -.-> rag;
	analyze -.-> respond;
	execute -.-> judge;
	execute -.-> respond;
	judge -.-> plan;
	judge -.-> respond;
	plan --> execute;
	rag --> respond;
	respond --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc

```
