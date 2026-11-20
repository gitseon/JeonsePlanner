# 전세자금 대출 플래너

서울 아파트 전세 실거래와 공시 대출 상품을 바탕으로 월 이자를 계산하고 상담 일정을 저장합니다. 대출 규정 질문에는 RegLens 색인에서 찾아 인용한 출처를 표시합니다.

> 이 결과는 공개 실거래 및 금융상품 공시 자료로 계산한 참고 정보입니다. 실제 대출 가능 여부와 금리·한도는 금융회사 심사에 따라 달라지며, 금융 전문가의 상담을 대신하지 않습니다.

- 필수 기능 F3001~F3019: 외부 데이터 조회, 제약 판단과 재계획, 조건이 이어지는 대화, 상담 일정·실행 로그 관리
- 선택한 심화 기능: F3020 로그 이상 징후 판정, F3022 RegLens 규정 검색. F3021과 F3023은 선택하지 않았습니다.

## 대표 요청

"마포구에서 전세 3억 이하, 자기자금 8천만 원, 월 이자 100만 원 이하" 처럼 말하면 다음을 합니다.

1. 요청에서 지역·보증금 상한·자기자금·월 이자 상한을 뽑고, 말하지 않은 조건은 비워 둡니다. 월 이자 상한이 있는데 자기자금을 말하지 않으면 Tool을 부르기 전에 되묻습니다.
2. 최근 실거래 전세, 공시 전세자금대출 상품, 기준금리를 조회합니다.
3. 월 이자를 계산해 조건에 맞는 전세 후보와 대출 상품 조합을 추천합니다. 판단 기준, 근거, 제외한 후보와 사유를 함께 보여 줍니다.
4. 조건에 맞는 후보가 없으면 재계획합니다(최대 3회). 한계에 이르면 상한에서 거꾸로 계산한 "가능한 최대 보증금"을 알려 주고 조건 조정을 묻습니다.
5. 마음에 드는 후보는 상담 일정으로 저장합니다.

## 기능

### 필수 기능

| 영역 | 내용 |
|---|---|
| Tool (F3001~F3004) | 외부 API Tool 3종을 이름·설명·입력 스키마와 함께 등록합니다. 모든 Tool은 예외 대신 `ok`/`error(code, message)`로 답합니다. `search_jeonse_deals`(실거래 전세), `get_jeonse_loan_products`(공시 대출 상품), `get_base_rate`(기준금리) |
| 요청 분석·계획·실행 (F3005~F3007) | 기준·선호·제약 조건 추출, 요청에 필요한 Tool만 계획, 앞선 결과를 합쳐 실행. Tool 하나가 실패해도 나머지는 계속합니다 |
| 제약 판단 (F3008) | 월 이자 = 대출 필요액(보증금 − 자기자금) × 공시 **최고 금리** ÷ 12 를 상한과 비교합니다. 개인별 금리·한도는 알 수 없어 계산하지 않고, 상한에서 역산한 최대 보증금을 제시합니다. 금액 계산은 소수 오차 없이 정확히 합니다 |
| 재계획 (F3009) | 조건에 맞는 후보가 없을 때만 조회 기간 확대(6개월) → 인접 구 → 금융권 확대(보험) 순으로 넓힙니다. 이미 받은 Tool 결과는 다시 호출하지 않고, 상한은 3회입니다 |
| 대화 맥락 (F3010) | 직전 조건과 요약만 기억합니다. Tool 원본 응답은 저장하지 않습니다. 바꾼 조건만 갱신합니다 |
| 최종 응답 (F3011) | 추천 항목, 판단 기준, 근거 Tool 결과, 제외 사유, 면책 안내 |
| 로깅 (F3012~F3014) | 메인 Agent는 단계·Tool 호출·LLM 판단을 이벤트로 발행하기만 하고, 로깅 Agent(LLM 미사용)가 구독해 세션별 실행 로그로 저장합니다. 로그는 조회·삭제만 되고 수정 API는 없습니다 |
| 계획 관리 (F3015~F3016) | 상담 일정 저장·조회·수정·삭제. 같은 날짜에 시간이 겹치면 저장은 하되 겹치는 계획을 함께 알립니다 |
| 서버·화면 (F3017~F3019) | FastAPI 서버와 화면 3개(대화, 계획 관리, 실행 로그). 실행 단계·Tool 호출 이력·재계획 지점·처리 중 상태·Tool 실패와 키 누락 안내를 보여 줍니다 |

### 심화 기능 적용 요약

- **F3020 로그 이상 징후 판정**: 실행 로그의 이벤트를 규칙으로 대조해 같은 Tool·같은 입력의 반복 호출, 재계획 상한 도달, 계획에 없던 Tool 호출을 찾습니다. 근거 이벤트가 없으면 "이상 없음"이 아니라 "판정 불가"로 남깁니다. 이상으로 판정한 실행에만 LLM이 원인을 진단하고, 진단은 판정과 분리해 저장합니다(정상 실행에는 LLM을 부르지 않습니다). 진단이 실패해도 판정과 로그는 남고, 진단에는 시간 제한이 있습니다. `GET /api/logs/{session_id}/verdict`와 로그 화면에서 확인합니다.
- **F3022 RegLens 규정 검색**: 2회차 RegLens가 만든 Chroma 색인을 읽기 전용으로 검색하는 로컬 Tool `search_regulations`. 중도상환수수료·설명의무처럼 공시 API로 알 수 없는 제도 질문에 쓰이고, 인용한 근거의 제목·조문·원문 링크를 보여 줍니다. 근거에 없는 내용은 "확인되지 않는다"고 답하고, 색인이 없으면 `NO_INDEX`로 안내합니다.

### 알아 둘 점

- 서울 25개 구만 지원합니다. 다른 지역을 말하면 서울의 구를 다시 묻습니다.
- 실거래가는 **이미 체결된 계약 기록**이며 현재 나와 있는 매물이 아닙니다. 응답과 화면에 조회한 계약월 범위를 표시합니다.
- 월 이자 판단은 만기일시상환 상품만 합니다. 분할상환 상품은 상환 기간을 알 수 없어 제외 사유와 함께 표시합니다.
- 상품의 한도 문구가 숫자로 읽히지 않으면 한도를 지어내지 않고 "한도 미확인(심사 필요)"으로 표시합니다. 실제 공시 문구 80개 중 79개를 읽습니다.

## 실행

프로젝트 루트에서 Python 3.12 가상환경을 활성화한 뒤 설치합니다.

```sh
python -m pip install -r backend/requirements.txt -r backend/requirements-dev.txt
```

`backend/.env.example`을 `backend/.env`로 복사하고 필요한 인증값을 입력합니다. 인증값은 `.env`에만 두고 저장소에는 올리지 않습니다(`.gitignore`에 포함).

| 설정 | 발급·사용처 |
|---|---|
| `GMS_KEY` | SSAFY GMS에서 발급한 키. 요청 분석·답변 생성·이상 징후 진단(Claude 또는 OpenAI 모델)과 규정 검색의 임베딩에 공통으로 사용하며, 별도의 Anthropic·OpenAI 키는 필요 없음 |
| `DATA_GO_KR_KEY` | 아파트 전월세 실거래가 API 활용신청 승인 후 발급받은 일반 인증키. [공공데이터포털](https://www.data.go.kr/data/15126474/openapi.do) |
| `FSS_FINLIFE_KEY` | 금융상품한눈에 Open API의 전세자금대출상품 인증키. [금융감독원 금융상품한눈에](https://finlife.fss.or.kr/) |
| `ECOS_KEY` | 기준금리 조회용 Open API 인증키. [한국은행 ECOS](https://ecos.bok.or.kr/api/) |
| `LAW_OC` | RegLens 본문 색인용 인증값. [국가법령정보 공동활용 신청](https://open.law.go.kr/LSO/information/guide.do) |

**LLM 모델 선택:** `CHAT_MODEL`(답변 생성)과 `FAST_MODEL`(요청 분석)에 설정한 이름으로 공급자가 정해집니다. 기본값은 둘 다 `claude-haiku-5-5`이며, 이름이 `claude`로 시작하면 GMS의 Anthropic 경로(`ANTHROPIC_BASE_URL`)를, 그 밖의 이름(예: `gpt-6.1-sol`, `gpt-6-luna`)이면 GMS의 OpenAI 호환 경로(`GMS_BASE_URL`)를 씁니다. 두 값을 서로 다른 공급자로 둘 수도 있습니다. **규정 검색의 임베딩은 항상 OpenAI 임베딩(`EMBEDDING_MODEL`)을 씁니다.** Claude에는 임베딩 모델이 없고, RegLens 색인이 같은 모델로 만들어져 있어 질의도 같아야 하기 때문입니다.

선택 설정(모두 `backend/.env.example`에 설명이 있습니다): `CHAT_MODEL`, `FAST_MODEL`, `ANTHROPIC_BASE_URL`, `LLM_MAX_TOKENS`(Claude 응답 최대 토큰, 기본 2048), `GMS_BASE_URL`, `EMBEDDING_MODEL`, `MAX_REPLAN`(재계획 상한, 기본 3), `DB_PATH`(기본 `planner.db`), `LLM_TIMEOUT_SEC`(기본 30), `LLM_MAX_RETRIES`(기본 1), `DIAGNOSIS_TIMEOUT_SEC`(기본 10), `REGLENS_CHROMA_DIR`. 타임아웃·재시도 값은 양수만 유효하고 아니면 기본값을 씁니다(재시도를 0으로 끄는 설정은 지원하지 않습니다).

키가 없을 때의 동작: `GMS_KEY`가 없으면 화면에 설정 안내가 나옵니다. 기준금리 조회(`ECOS_KEY`)가 실패해도 추천은 계속하고 그 Tool의 실패를 표시합니다. 실거래(`DATA_GO_KR_KEY`)나 대출 상품(`FSS_FINLIFE_KEY`) 조회가 안 되면 다시 시도해도 같으므로 재계획하지 않고 안내만 합니다. 키 값과 오류 상세는 화면·API 응답에 나타나지 않습니다.

백엔드와 프론트엔드는 터미널 두 개에서 실행합니다.

```sh
cd backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

```sh
python -m http.server 5500 --bind 127.0.0.1 --directory frontend
```

- 대화는 [로컬 웹 화면](http://127.0.0.1:5500/)을 열고, API는 [Swagger UI](http://127.0.0.1:8000/docs)에서 확인합니다.
- API 키와 응답 형식은 `backend`에서 `python scripts/check_apis.py`로 확인할 수 있습니다(키 값은 출력하지 않습니다).
- 테스트는 모두 오프라인으로 돌며 실제 키와 네트워크에 닿지 않습니다. `backend`에서 `python -m pytest -q`, 프로젝트 루트에서 `node --test "frontend/tests/*.test.js"`(또는 `frontend`에서 `node --test`)를 실행합니다.

## 규정 색인 준비

규정 검색(F3022)은 RegLens가 만든 색인이 있어야 실제로 동작합니다. JeonsePlanner와 RegLens를 같은 상위 폴더에 둡니다. 두 프로젝트는 같은 Chroma 색인과 임베딩 모델을 사용합니다. 아래 명령은 공용 Python 가상환경에서 상위 폴더를 기준으로 실행합니다.

1. `JeonsePlanner/backend/requirements.txt`의 패키지를 설치하고 `JeonsePlanner/backend/.env`에 `GMS_KEY`를 설정합니다. 법령 본문을 수집하려면 법제처 Open API 인증값 `LAW_OC`도 설정합니다.
2. RegLens의 메타데이터 색인을 처음 만들 때는 `RegLens/.env`에도 `GMS_KEY`를 설정하고 `python RegLens/scripts/index_meta.py`를 실행합니다.
3. 색인 위치를 확인합니다. 기본 색인 경로는 `RegLens/data/chroma`입니다. 다만 **RegLens 폴더 경로에 한글이 있으면 RegLens가 색인을 `%LOCALAPPDATA%\reglens\chroma`에 만듭니다**(Chroma가 한글 경로에 인덱스를 저장하지 못하기 때문). 이 경우와 경로를 직접 바꾼 경우에는 두 프로젝트의 `REGLENS_CHROMA_DIR`에 같은 절대 경로를 설정합니다. RegLens에서 임베딩 설정을 바꿨다면 JeonsePlanner의 `EMBEDDING_MODEL`과 `GMS_BASE_URL`도 맞춥니다.
4. `python JeonsePlanner/backend/scripts/seed_reglens.py`를 실행합니다(`--dry-run`으로 계획만 확인할 수 있습니다). 스크립트가 현재 본문 청크 수를 항목별로 표시합니다. 같은 색인에서 다시 실행하면 기존 청크를 재사용합니다.

메타데이터 색인이 없으면 규정 질문에 `NO_INDEX` 안내를 표시합니다. 본문을 찾지 못하면 검색된 항목의 목적·조문 제목 등 메타데이터로 답변 범위를 제한합니다.

## 구조

```
backend/
  app/
    tools/           Tool 구현과 등록(molit, finlife, ecos, regulation, registry)
    agent/           분석·계획·실행·판단·응답과 LangGraph 그래프
    domain/          서울 25개 구 코드·인접 구, 금액 변환·표시
    events/          이벤트 발행·구독(발행하는 쪽은 구독자를 모릅니다)
    logging_agent/   로깅 Agent(수집·저장, 이상 징후 판정)
    store/           SQLite 저장소(상담 일정, 실행 로그)
    api/             FastAPI 라우터(chat, plans, logs, health)
  scripts/           check_apis.py(API 확인), seed_reglens.py(규정 색인)
  tests/             오프라인 테스트와 합성·실제 응답 샘플(fixtures)
frontend/            HTML/CSS/JavaScript 화면 3개(백엔드 API만 호출)
docs/                기획 검증, Agent 설계, Tool 정의, API 명세, 검증 결과
```

## 외부 API 출처와 이용 조건

| 출처 | 용도 | 이용 조건·호출 한도 |
|---|---|---|
| 국토교통부 아파트 전월세 실거래가(공공데이터포털 `RTMSDataSvcAptRent`) | 전세 후보와 보증금 | 포털 안내: 무료, 이용허락범위 제한 없음, 개발계정 트래픽 10,000(운영계정은 활용사례 등록 후 증설 신청) |
| 금융감독원 금융상품한눈에(`rentHouseLoanProductsSearch`) | 전세자금대출 상품·금리·한도 | 개인 계정 일일 10,000건. 실시간 연동을 허용하며 제공 정보의 복제·저장·전송을 제한하므로 저장하지 않고, 상품 정보를 보여 주는 화면에는 약관 제9조 제4항에 따라 출처(금융상품통합비교공시시스템(금융감독원) 금융회사 상품정보)를 표시합니다. [공식 이용약관](https://finlife.fss.or.kr/finlife/api/finlifeApiKey/list.do?menuNo=700034) |
| 한국은행 ECOS(`StatisticSearch`, 기준금리 `722Y001`) | 기준금리 | 출처 표시 및 인증키 관리 의무. 호출 한도는 3분 내 300회이며 넘으면 `ERROR-602`로 30분간 사용이 제한됩니다(한국은행 통계플랫폼팀 문의 답변). 대화 한 번에 1회 호출해 한도에 걸릴 일이 거의 없습니다. [ECOS 개발 명세와 하단 이용약관](https://ecos.bok.or.kr/api/#/DevGuide/DevSpeciflcation) |
| 국가법령정보 공동활용(법제처) · RegLens | 대출 관련 법령·감독규정 본문과 색인 | 법령 본문 수집에는 승인된 `LAW_OC`가 필요합니다. 법령·고시·훈령은 저작권법 제7조에 따라 보호받지 않는 저작물이며 출처를 표시합니다. 정확한 약관과 `LAW_OC` 사용 규정은 [open.law.go.kr](https://open.law.go.kr/)에서 확인하세요 |
| SSAFY GMS | LLM(Claude·OpenAI 모델)·임베딩 호출 | 호출량은 GMS 계정 한도를 따릅니다 |

각 Tool의 호출 방식과 실패 처리는 [Tool 정의](docs/tool-spec.md)에 있습니다.

## 문서

- [JeonsePlanner 요구사항 정의와 기획 검증](docs/planning.md#jeonseplanner-요구사항-정의)은 기능별 적용 범위와 확인 기준을 정리합니다. 과정에서 제공한 원본 정의서는 상위 `AICorePJT/requirements/`에 있습니다.
- [기획 검증](docs/planning.md) · [Agent 설계](docs/agent-design.md) · [Tool 정의](docs/tool-spec.md) · [API 명세](docs/api-spec.md) · [검증 결과와 실행 샘플](docs/verification.md)
- 실데이터 결과와 실행 로그, 외부 API 이용 조건, `LAW_OC` 본문 색인 확인 결과는 [검증 결과](docs/verification.md)에 기록했습니다.
- [작성한 공식 셀프 체크리스트](docs/verification/self-checklist.xlsx)에 32개 항목의 결과와 증빙을 정리했습니다.
