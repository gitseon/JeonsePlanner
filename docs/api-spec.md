# API 명세

기본 주소는 `http://127.0.0.1:8000`이다. [Swagger UI](http://127.0.0.1:8000/docs)와 [OpenAPI 스키마](http://127.0.0.1:8000/openapi.json)에서 요청·응답 필드 전체를 확인할 수 있다. 금액은 정수 원 단위, 금리는 연 백분율이다.

| 메서드와 경로 | 요청 | 성공 응답 |
|---|---|---|
| `GET /api/health` | 없음 | 200. GMS·실거래·금감원·ECOS 키와 규정 색인 설정 상태 |
| `POST /api/chat` | `message` 1~500자, 선택 `session_id` 1~64자(영문·숫자·밑줄·하이픈) | 200. 세션 ID, 의도와 조건, 답변, 추천·제외 후보, 판단 기준, Tool 오류·실행 단계·재계획 수, 추가 질문, 인용 출처 |
| `GET /api/plans` | 없음 | 200. 상담 일정 목록 |
| `POST /api/plans` | 제목과 일정 날짜, 선택 시작·종료 시각과 매물·상품·금액·메모 | 201. 저장한 `plan` 및 `overlaps` |
| `GET /api/plans/{plan_id}` | 계획 ID | 200. 계획 1건 |
| `PUT /api/plans/{plan_id}` | 생성과 같은 본문 | 200. 수정한 `plan` 및 `overlaps` |
| `DELETE /api/plans/{plan_id}` | 계획 ID | 204 |
| `GET /api/logs` | 없음 | 200. 세션별 시작·종료 시각, 이벤트와 재계획 수 |
| `GET /api/logs/{session_id}` | 세션 ID | 200. `seq` 순으로 정렬한 이벤트 |
| `GET /api/logs/{session_id}/verdict` | 세션 ID | 200. 최근 판정, 경고 목록, 별도 진단 문장, 저장 시각 |
| `DELETE /api/logs/{session_id}` | 세션 ID | 204. 세션 이벤트와 판정 삭제 |

같은 `session_id`를 보내면 이전 계획 조건을 재사용한다. 예를 들어 `{"message":"마포구 전세 3억"}`의 응답에서 받은 값을 다음 요청 `{"session_id":"받은_ID","message":"서대문구로 바꿔줘"}`의 세션 ID로 사용한다. 대화 실행 오류는 HTTP 200의 `error` 객체에 `LLM_KEY_MISSING` 또는 `INTERNAL`로 들어간다. 개별 Tool 실패는 `tool_errors`와 해당 `tool_result` 단계에서 확인한다. 규정 답변의 `sources`에는 `number`, `title`, `articles`, `source_type`, `url`이 포함된다.

일정 날짜는 `YYYY-MM-DD`, 시각은 `HH:MM` 형식이다. 시작과 종료 시각을 모두 지정한 일정끼리만 같은 날의 시간 겹침을 확인한다. 겹침이 있어도 저장되고 경고용 목록이 반환된다. 존재하지 않는 계획·로그는 404, 입력 검증 실패는 422다. 기존 로그에 저장된 판정이 없으면 `undetermined`이며 경고 목록은 비어 있다.
