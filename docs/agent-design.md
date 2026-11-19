# Agent 설계 — 메인 Agent 루프

선택한 심화 기능은 F3020(로그 이상 징후 판정)과 F3022(RegLens 규정 검색)다. F3021과 F3023은 선택하지 않았다.

`backend/app/agent/graph.py`의 LangGraph 그래프다. 아래 다이어그램은 `build_graph(...).get_graph().draw_mermaid()` 출력을 그대로 붙였다(점선은 조건 분기).

- `analyze` 뒤: `other` 또는 되물을 조건이 있으면 `respond`, `regulation`이면 `rag`, 그 밖에는 `plan`.
- `rag`는 `search_regulations`를 한 번 호출한다. 답변에 실제 인용된 출처의 번호·제목·조문·유형·URL을 응답으로 전달한다. 근거 본문은 프롬프트에만 사용하고 실행 이벤트에는 조회 결과의 요약을 남긴다.
- `execute` 뒤: 실거래·대출 상품 Tool이 키 오류·외부 오류로 데이터를 하나도 못 받으면 재계획 없이 `respond`(`TOOL_UNAVAILABLE`).
- `judge` 뒤: 적합 후보가 있으면 `respond`, 없으면 `MAX_REPLAN`(3)까지 `plan`으로 돌아가 탐색을 넓히고(기간 확대 → 인접 구 → 보험), 상한에 이르면 `REPLAN_LIMIT`로 `respond`.

## 단계별 입력과 출력

| 단계 | 입력 | 출력과 판단 |
|---|---|---|
| `analyze` | 사용자 문장, 이전 조건, 직전 추가 질문 | 빠른 LLM이 의도와 이번 턴에 말한 조건을 추출한다. 계획 요청의 충족 조건만 병합하고 필요한 값을 되묻는다. |
| `plan` | 계획 조건, 재계획 라운드 | 호출할 Tool과 인자 목록을 규칙으로 만든다. |
| `execute` | 작업 목록, 이 턴의 호출 캐시 | 중복 호출을 피하고 매물·상품을 ID 기준으로 누적한다. 기준금리 누락은 계속 진행할 수 있으며 필수 실거래·상품 조회가 막히면 조기 종료한다. |
| `judge` | 누적된 후보와 상품, 사용자 조건 | 적합·제외 결과와 계산 기준을 만든다. 후보가 없으면 범위를 넓히거나 종료한다. |
| `rag` | 검색용 질문 | Chroma 검색 결과를 토대로 답변을 생성하고 유효한 인용을 검사한다. |
| `respond` | 판정 결과 또는 규정 답변, 실행 로그 | 참고용 안내, 인용 출처와 조건 조정 질문을 조합한다. 사용법 요청은 빠른 LLM이 답한다. |

대출 필요액은 `max(보증금 - 자기자금, 0)`이다. 만기일시상환 상품의 공시 최고 연금리를 적용해 `올림(대출 필요액 × 연금리 ÷ 100 ÷ 12)`로 월 이자를 계산한다. 월 상한은 최고 금리 기준 월 이자와 비교한다. 월 이자 기준 최대 보증금은 공시 최고 금리 중 가장 낮은 금리로 역산한 대출액에 자기자금을 더한 참고값이다. 후보별 판단에서는 파싱 가능한 상품 한도를 별도로 적용한다. 금리가 범위로 공시되면 최저 금리의 추정치도 보여 준다. 사용자에게 월 상한이 있고 자기자금 정보가 없으면 계산 전에 되묻는다.

초기 조회 범위는 3개월이고 은행 공시를 사용한다. 실패가 빈 결과라면 6개월로 확대하고, 인접 구를 조회한 뒤 보험권 상품을 추가한다. 사용자 입력 보증금·면적 등의 고정 조건은 라운드마다 유지한다. 인증 또는 외부 통신 장애로 필수 데이터가 없으면 범위를 확대해도 조회할 수 없으므로 중단한다.

## 이벤트, 메모리와 로그 판정

단계 진입·완료(`step_start`, `step_end`), 호출·결과(`tool_call`, `tool_result`), 분기 판단(`decision`), 재계획(`replan`), 예외(`error`)를 이벤트 버스로 보낸다. 호출과 결과는 `call_id`로 연결된다. 로깅 Agent가 이벤트를 SQLite에 기록한다.

같은 세션에서는 요청을 직렬화한다. LangGraph의 메모리 체크포인터가 계획 조건과 최근 5턴의 요약을 이어 준다. 실행 결과와 인용 정보는 매 턴 초기화되며, 외부 응답 원본과 규정 본문은 체크포인트에 저장하지 않는다. 서버를 재시작하면 대화 메모리는 초기화되고 SQLite 일정·로그·판정은 유지된다.

로깅 Agent는 최근 턴의 계획과 호출을 비교해 동일 인자 재호출, 재계획 상한 도달, 계획에 없는 호출을 탐지한다. 계획이 없는 턴은 판정 불가다. 메인 그래프는 답변 단계에서 규칙 판정을 상태에 기록한다. 이상이 있으면 먼저 판정과 경고를 저장하고 요약된 실행 정보를 LLM에 전달해 원인 진단을 별도로 저장한다. 진단 실패 시 판정은 보존된다.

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
