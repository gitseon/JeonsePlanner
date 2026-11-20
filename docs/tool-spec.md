# Tool 정의

레지스트리의 Tool은 검색 목적, JSON Schema 인자, 실행 함수와 `external` 또는 `local` 유형을 갖는다. 실행 결과는 성공 시 `{"ok": true, "data": ...}`, 실패 시 `{"ok": false, "error": {"code": "...", "message": "..."}}` 형식이다.

| Tool | 유형·용도 | 입력 | 성공 데이터 |
|---|---|---|---|
| `search_jeonse_deals` | 외부, 서울 아파트 전세 실거래 | 서울 구 `gu`, `months` 1~12(기본 3), 선택 `deposit_max_won`·`area_min` | 구·법정동 코드·조회 기간·데이터 안내, 전세 계약 최대 20건(단지·동·전용면적·계약일·보증금 등) |
| `get_jeonse_loan_products` | 외부, 전세자금대출 공시 | `fin_group` 은행 `bank`(기본) 또는 보험 `insurance` | 금융권, 공시월, 상품별 기관·이름·금리 범위·상환방식·대출한도 문구, 금리 누락으로 제외한 상품 |
| `get_base_rate` | 외부, 한국은행 기준금리 참고 | `months` 1~36(기본 12) | 최신 월·금리, 월별 시계열, 최근 네 관측치의 금리 변화 여부 |
| `search_regulations` | 로컬 Chroma 검색, 질문 임베딩에 GMS 사용 | `question` 1~500자, `k` 1~10(기본 6) | `full` 또는 `meta_only`, 근거별 번호·유형·제목·URL·조문·발췌문. 채팅 API는 인용된 근거의 서지 정보만 반환 |

외부 Tool의 공통 실패 코드는 `BAD_ARGUMENT`, `INVALID_KEY`, `NO_DATA`, `UPSTREAM_ERROR`다. 대출 상품 Tool은 전체 상품 금리가 비면 `NO_RATE`를 반환한다. 규정 검색은 `BAD_ARGUMENT`, `INVALID_KEY`, `UPSTREAM_ERROR`, `NO_INDEX`를 반환한다. `NO_INDEX`는 색인 DB 파일 또는 비어 있지 않은 메타데이터 컬렉션이 없을 때 사용한다. 등록되지 않은 Tool 이름은 `NOT_FOUND`로 처리한다.

## 데이터 출처와 호출 한도

- **국토교통부** `RTMSDataSvcAptRent`에서 체결된 계약을 조회한다. 포털은 무료, 이용허락범위 제한 없음, 개발계정 신청 가능 트래픽 10,000을 안내한다. 운영계정은 활용사례 등록 후 증설을 신청할 수 있다. 프로젝트는 구·월별 최대 5페이지를 조회한다. 4개월 이상 조회할 때 첫 달을 먼저 확인하고 그다음 월은 한 Tool 호출당 최대 3개씩 동시에 조회한다. [API 제공정보](https://www.data.go.kr/data/15126474/openapi.do)
- **금융감독원** `rentHouseLoanProductsSearch`에서 금융회사가 공시한 조건을 조회한다. 공식 약관에 따르면 개인은 하루 10,000건까지 조회할 수 있고, 법인·단체는 건수 제한 대신 IP 주소 제한이 적용된다. 인증키 양도와 공유는 금지된다. 제9조는 실시간 서비스 연동을 허용하고 제공 정보의 복제·저장·전송을 제한한다. 제9조 제4항은 제공받은 정보로 만든 화면에 "금융상품통합비교공시시스템(금융감독원) 금융회사 상품정보"를 사용한 결과임을 명시하도록 요구하며, 앱은 대화·계획 관리 화면의 고정 문구와 상품 정보가 나오는 답변 카드에 이를 표시한다. 앱은 금융권별 최대 10페이지를 조회하고 검증용 원본은 저장하지 않는다. [금융상품한눈에 이용약관](https://finlife.fss.or.kr/finlife/api/finlifeApiKey/list.do?menuNo=700034)
- **한국은행** `StatisticSearch`의 `722Y001/M/0101000`에서 월별 기준금리를 조회한다. 프로젝트는 한 요청에서 최대 36개월을 조회하고 한국은행을 출처로 표시한다. 공식 약관은 인증키 발급일부터 2년간 이용할 수 있고 만료 전 연장할 수 있다고 안내한다. 한국은행 통계플랫폼팀 문의 답변에 따르면 3분 내 300회 이상 호출하면 호출건수 초과(`ERROR-602`)로 30분간 사용이 제한되고, 30분 뒤 다시 사용할 수 있다. 공개 약관과 명세에는 이 수치가 없고 문의 회신으로 확인했다. 앱은 대화 한 번에 이 Tool을 한 번 부르며, 제한 오류는 `UPSTREAM_ERROR`로 처리해 추천은 계속한다. [ECOS 개발 명세와 하단 이용약관](https://ecos.bok.or.kr/api/#/DevGuide/DevSpeciflcation)
- **RegLens** 전체 색인에서 현행 본문 청크를 먼저 검색한다. 사용할 본문이 없으면 메타데이터 상위 3개를 반환한다. `full`은 본문 청크를 검색했다는 뜻이다. 질문에 답할 근거가 부족하면 채팅은 확인할 수 없다고 안내한다. 법령·행정규칙 본문 수집에는 승인된 법제처 인증값이 필요하다. LLM과 임베딩 호출량은 GMS 계정 한도를 따른다. [국가법령정보 공동활용](https://open.law.go.kr/LSO/information/guide.do)

## 등록과 확장

`backend/app/tools/`에 Tool 함수를 구현하고 `Tool(name, description, parameters, func, kind)`를 만든 뒤 `registry.py`의 레지스트리에 등록한다. `catalog()`는 선언을 나열하고 `run_tool(name, args)`는 공통 응답 형식으로 실행한다. 계획 흐름에서 사용하려면 `agent/planning.py`에 호출 조건을 추가하고 `agent/executor.py`에서 결과를 합치는 방식을 정의한다. 오류 응답과 이벤트에는 인증값이나 외부 예외 원문을 포함하지 않는다.
