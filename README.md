# JeonsePlanner | 전세자금 대출 플래너

**내 예산으로 어느 정도의 전세를 알아볼 수 있을까?** 서울 아파트 전세 실거래와 금융상품 공시를 조회해 보증금·자기자금·월 이자 한도에 맞는 조합을 보여주는 SSAFY AI 코어 프로젝트입니다. 후보가 부족하면 조회 범위를 단계적으로 넓히고, 대출 규정 질문에는 RegLens에서 찾은 조문과 원문 링크를 제공합니다.

> 실거래 데이터는 이미 체결된 계약 기록입니다. 대출 조건은 공개 공시를 바탕으로 한 추정치이며, 실제 적용 금리와 한도는 금융회사 심사에 따라 달라집니다.

![전세 후보와 예상 월 이자를 보여주는 대화 화면](docs/verification/chat-recommendation.png)

[로컬 실행](#로컬-실행) · [규정 색인 준비](#규정-색인-준비) · [검증 결과](#검증-결과) · [설계 문서](#설계-문서)

## 주요 기능

| 기능 | 동작 |
| --- | --- |
| 전세 예산 추천 | 예를 들어 “마포구 전세 3억 이하, 자기자금 8천만 원, 월 이자 100만 원 이하”를 입력하면 전세 보증금과 공시 대출금리를 비교합니다. 필수 조건이 빠지면 API 호출 전에 되묻고, 추천 근거와 제외 사유를 표시합니다. |
| 제약을 유지하는 재계획 | 자기자금과 월 이자 상한을 유지하며 **조회 기간 확대 → 인접 구 → 보험권 추가** 순으로 최대 3회 재계획합니다. 후보가 없으면 월 이자 상한에서 역산한 최대 보증금을 안내합니다. |
| 법령 근거 검색 | RegLens의 Chroma 색인에서 현행 조문 본문을 먼저 검색합니다. 본문 근거가 없으면 메타데이터로 답변 범위를 제한하고, 확인 가능한 근거에는 조문과 링크를 붙입니다. |
| 상담 일정과 실행 로그 | 후보를 상담 일정으로 저장하고 시간 겹침을 확인합니다. 실행 로그에서 도구 호출과 재계획을 확인할 수 있으며, 이상 징후로 판정된 실행에만 LLM 진단을 수행합니다. |

추천은 서울 25개 구의 아파트 전세를 지원합니다. 월 이자는 만기일시상환 상품의 **필요 대출액 × 공시 최고금리 ÷ 12**로 계산하며, 숫자로 확인할 수 없는 상품 한도는 화면에 별도로 표시합니다.

## 구조

```mermaid
flowchart LR
    UI["대화 · 일정 · 실행 로그"] --> API["FastAPI"]
    API --> G["LangGraph"]
    G --> A["분석 → 계획 → 실행 → 판단"]
    A -->|"후보 부족"| R["조건을 유지해 재계획"]
    R --> A
    A -->|"전세·대출 조회"| T["국토교통부 · 금감원 · ECOS"]
    A -->|"규정 질문"| L["RegLens · Chroma"]
    A --> E["이벤트 · 로그 판정"]
    E --> DB[("SQLite")]
    API -->|"상담 일정"| DB
```

백엔드는 **Python · FastAPI · LangGraph**, 일정과 실행 로그는 **SQLite**, 규정 검색은 **Chroma**를 사용합니다. 프론트엔드는 HTML·CSS·JavaScript로 구성되어 별도 빌드 없이 실행할 수 있습니다.

## 로컬 실행

Python 3.12 가상환경을 활성화한 뒤 프로젝트 루트에서 설치합니다.

```sh
python -m pip install -r backend/requirements.txt -r backend/requirements-dev.txt
```

[`backend/.env.example`](backend/.env.example)을 `backend/.env`로 복사하고 사용할 기능의 인증값을 설정합니다.

| 환경변수 | 사용처 |
| --- | --- |
| `GMS_KEY` | SSAFY GMS의 요청 분석, 답변 생성, 이상 징후 진단 및 임베딩 |
| `DATA_GO_KR_KEY` | 국토교통부 아파트 전월세 실거래. [공공데이터포털](https://www.data.go.kr/data/15126474/openapi.do) |
| `FSS_FINLIFE_KEY` | 전세자금대출 상품 공시. [금융감독원 금융상품한눈에](https://finlife.fss.or.kr/) |
| `ECOS_KEY` | 한국은행 기준금리. 기준금리 조회 실패 시에도 실거래와 대출 상품을 조회할 수 있으면 추천을 계속합니다. [한국은행 ECOS](https://ecos.bok.or.kr/api/) |
| `LAW_OC` | 현행 법령 본문 수집. 만들어 둔 색인을 조회할 때는 본문 수집용 인증값이 필요하지 않습니다. [국가법령정보 공동활용](https://open.law.go.kr/LSO/information/guide.do) |

`CHAT_MODEL`과 `FAST_MODEL`은 기본으로 `claude-haiku-5-5`를 사용합니다. `claude`로 시작하는 모델은 GMS의 Anthropic 경로를, 나머지는 OpenAI 호환 경로를 사용합니다. 규정 검색용 임베딩 모델은 RegLens의 색인과 같아야 합니다.

터미널 두 개에서 각각 실행합니다.

```sh
# 터미널 1 · 프로젝트 루트에서 시작
cd backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

```sh
# 터미널 2 · 프로젝트 루트에서 시작
python -m http.server 5500 --bind 127.0.0.1 --directory frontend
```

[웹 화면](http://127.0.0.1:5500/) · [Swagger UI](http://127.0.0.1:8000/docs) · [설정 상태](http://127.0.0.1:8000/api/health)

외부 API 연결은 `backend`에서 `python scripts/check_apis.py`로 확인합니다. 인증값 자체는 출력하지 않습니다. 데이터 출처와 이용 조건, 호출 한도는 [Tool 정의서](docs/tool-spec.md)에 정리했습니다.

## 규정 색인 준비

1. [RegLens](https://github.com/gitseon/RegLens)와 JeonsePlanner를 같은 상위 폴더에 두고, RegLens 안내에 따라 메타데이터 색인을 만듭니다. 기본 색인 경로는 `RegLens/data/chroma`입니다.
2. 색인 경로를 바꿨거나 한글 경로 문제로 RegLens가 다른 경로에 생성했다면 `REGLENS_CHROMA_DIR`에 같은 절대 경로를 설정합니다. JeonsePlanner의 `EMBEDDING_MODEL`도 색인을 만들 때 쓴 모델과 맞춥니다.
3. 현행 법령 본문을 추가하려면 `backend/.env`에 `LAW_OC`를 설정하고 프로젝트 루트에서 `python backend/scripts/seed_reglens.py`를 실행합니다. `--dry-run`으로 수집 계획을 확인할 수 있습니다.

색인이 없으면 규정 질문에 준비 안내를 표시합니다. 전세 예산 추천은 별도의 외부 API로 실행합니다.

## 검증 결과

| 항목 | 제출본 검증 |
| --- | --- |
| 자동 테스트 | 백엔드 **634개**, 프론트엔드 **56개** 통과 |
| 금감원 대출 한도 추출 | 실데이터 옵션 80개 중 **30개 → 79개** |
| 법령 검색 평가 | 동일 질문 20개의 상위 6건에서 예상 법령명 포함 **12/20 → 20/20**, 예상 핵심어 포함 **12/20 → 19/20** |
| 재계획 성능 | 동일 입력의 재계획 2회 경로 **14.51초 → 8.92초**. 재계획 3회와 이상 진단을 포함한 경로는 **20.40초**로, 15초 목표를 후속 과제로 남겼습니다. |

법령 수치는 검색 결과에 기대 항목이 포함된 횟수입니다. 응답 시간은 동일 설정에서 측정한 단발 값입니다. 시나리오별 기록과 화면은 [검증 문서](docs/verification.md)에서 확인할 수 있습니다.

자동 테스트는 외부 API 키 없이 실행할 수 있습니다.

```sh
# 백엔드 · backend 폴더에서 실행
python -m pytest -q
```

```sh
# 프론트엔드 · 프로젝트 루트에서 실행
node --test "frontend/tests/*.test.js"
```

## 설계 문서

| 문서 | 내용 |
| --- | --- |
| [기획 및 요구사항](docs/planning.md) | 지원 범위, 기능 ID, 확인 기준 |
| [Agent 설계](docs/agent-design.md) | LangGraph 흐름, 제약 판단, 로그와 이상 진단 |
| [Tool 정의](docs/tool-spec.md) | 외부 API, 입출력, 에러 처리 |
| [API 명세](docs/api-spec.md) | 채팅, 일정, 로그, 설정 상태 API |
| [검증 기록](docs/verification.md) | 화면, 실데이터 실행, 규정 검색 평가, 체크리스트 집계 |
