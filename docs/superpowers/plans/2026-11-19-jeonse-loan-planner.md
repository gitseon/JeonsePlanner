# 전세자금 대출 플래너 (Agent 기반 도메인 플래너) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** "마포구에서 전세 3억 이하, 자기자금 8천만 원, 월 이자 100만 원 이하" 같은 요청을 분석해 실거래가·대출 공시·기준금리 Tool을 호출하고, 최고 금리 기준 월 부담을 계산해 조건을 충족하는 전세 후보 × 대출 상품 조합을 제안하며, 충족 후보가 없으면 재계획하고, 실행 과정을 로깅 Agent가 기록하는 FastAPI + 정적 프론트엔드 서비스.

**Architecture:** `backend/app` 아래 tools(외부 API 래핑 + RegLens 검색) · events(발행/구독) · agent(LangGraph 메인 루프) · logging_agent(구독자, LLM 미사용) · store(SQLite) · api(FastAPI)를 파일로 나눈다. 메인 Agent는 `analyze → plan → execute → judge → (replan → plan) → respond` 그래프이며 이벤트 버스에 발행만 한다. 계산·판정·지역코드 변환처럼 모델 판단이 필요 없는 일은 Tool이 아니라 실행 흐름의 순수 함수로 둔다. `frontend/`는 순수 HTML/CSS/JS.

**Tech Stack:** Python 3.12(.venv), langgraph 1.2.10, langchain-openai 1.4.3(SSAFY GMS), FastAPI 0.141.1, SQLite(`sqlite3`), requests, chromadb 1.5.9 + langchain-chroma 1.1.0(RegLens 색인 읽기), pytest, Vanilla JS.

**프로젝트 폴더:** `C:/giseon/AICorePJT/JeonsePlanner/` (독립 git 저장소). 이 문서의 모든 상대 경로는 이 폴더 기준이다.

**Spec:** `../requirements/AI코어프로젝트_3회차_요구사항정의서.md`
**RAG 원천:** `../RegLens/` (2회차 산출물, 금융위원회 소관 법령·감독규정 249건 색인 파이프라인)

## 도메인 확정 근거 (docs/planning.md에 그대로 옮긴다)

| 조건 | 내용 |
|---|---|
| 외부 API 3종 | ① 국토교통부 아파트 전월세 실거래가(공공데이터포털 `RTMSDataSvcAptRent`) — 전세 후보·보증금 ② 금융감독원 금융상품통합비교공시 `rentHouseLoanProductsSearch` — 전세자금대출 상품·금리 범위·상환방식 ③ 한국은행 ECOS `StatisticSearch` 722Y001 — 기준금리 추이(보조 정보) |
| 판단이 필요한 요청 | 대출 필요액(보증금 − 자기자금) × 최고 금리 ÷ 12 ≤ 월 부담 상한. 개인 금리는 API로 알 수 없으므로 최고 금리로 판정하고 상한에서 역산한 "가능한 최대 보증금"을 제시 |
| 재계획 | 충족 조합이 0건일 때만: 조회 기간 확대 → 인접 구 → 금융권 확대(은행 → 보험) → 상한 도달 시 조건 조정 질문 |
| 저장할 결과물 | 대출 상담·매물 확인 계획(일정 날짜·시작/종료 시각, 매물, 상품, 대출액, 월 이자) — 같은 날짜 시간 겹침 알림 |
| 위험 도메인 | 금융 → 면책 문구를 모든 계획 응답과 화면에 표시 |
| Tool 없이 LLM만 답하면 틀리는 점 | ① 마포구 최근 전세 보증금 수준을 지어냄 ② 은행별 현재 공시 금리 범위를 모름 ③ 현재 기준금리를 학습 시점 값으로 답함 |

## Global Constraints

- Python 3.10+. `backend/requirements.txt` 스펙 고정 버전: `langgraph==1.2.10`, `langchain==1.3.14`, `langchain-openai==1.4.3`, `langchain-core==1.6.0`, `langchain-text-splitters==1.1.2`, `openai==2.54.0`, `python-dotenv==1.2.3`, `requests==2.34.2`, `langsmith==0.10.17`, `typing-extensions==4.16.0`, `fastapi==0.141.1`, `uvicorn[standard]==0.52.4`, `pydantic==2.13.5`, `google-api-python-client==2.201.0`, `google-auth-oauthlib==1.5.0`, `google-auth-httplib2==0.4.3`, `chromadb==1.5.9`. RegLens와 같은 `langchain-chroma==1.1.0` 추가. 개발용 `pytest`, `httpx`는 `requirements-dev.txt`.
- 환경변수(NF3001): `GMS_KEY`(RegLens와 동일 이름), `CHAT_MODEL`(기본 `gpt-6.1-sol`), `FAST_MODEL`(기본 `gpt-6-luna`), `GMS_BASE_URL`(기본 `https://gms.ssafy.io/gmsapi/api.openai.com/v1/`), `EMBEDDING_MODEL`(기본 `text-embedding-3-small`), `DATA_GO_KR_KEY`, `FSS_FINLIFE_KEY`, `ECOS_KEY`, `MAX_REPLAN`(3), `DB_PATH`(`planner.db`), `REGLENS_CHROMA_DIR`(기본: 프로젝트 폴더 기준 `../RegLens/data/chroma`, 즉 `C:/giseon/AICorePJT/RegLens/data/chroma` — `config.py`가 `Path(__file__)`로 계산). `.env`는 커밋 금지, `.env.example`만.
- 금액은 내부적으로 **원 단위 int**. 실거래가 응답의 보증금(만원, 쉼표 문자열)은 `× 10000`으로 변환. 화면 표시는 `1억 2,000만 원` 형식.
- Tool 응답: `{"ok": true, "data": ...}` / `{"ok": false, "error": {"code", "message"}}`, 예외 미전파(NF3003). 실패 코드: `BAD_ARGUMENT`, `INVALID_KEY`, `NOT_FOUND`, `NO_DATA`, `NO_RATE`(금리 정보 비어 있음), `NO_INDEX`(RAG 색인 없음), `UPSTREAM_ERROR`.
- 오류 메시지·API 응답에 키, URL 쿼리, 스택트레이스 금지(NF2002·NF3002).
- `MAX_REPLAN = 3`(NF3004). 로깅 Agent는 LLM 미사용, 실행 로그 수정 API 없음.
- 면책 문구(고정, F3011):
  `"이 결과는 공개된 실거래·금융상품 공시 정보로 계산한 참고 자료입니다. 실제 대출 가능 여부와 금리·한도는 금융회사 심사에 따라 달라지며, 금융 전문가의 상담을 대신하지 않습니다."`
- 출처·이용 조건(NF3007)은 `docs/tool-spec.md`·README에 기록. 호출 한도는 Task 1에서 각 포털 화면으로 확인한 값만 적는다(추정치 기재 금지).

## Review Focus

1. **실거래가는 과거 계약 기록이다** — "지금 나와 있는 매물"이 아니다. 응답과 화면에 `"최근 N개월 실거래 기준"`과 조회한 계약 월 범위를 항상 밝힌다. 이번 달 데이터가 비어 있으면 직전 달로 넘어가고 `estimated: true`. → Task 2 테스트.
2. **한도 문구를 숫자로 지어내지 않는다** — `loan_lmt`는 자유 텍스트("임차보증금의 80% 이내, 최대 2억원"). 비율·최대액은 정규식으로 확실히 읽힐 때만 쓰고, 못 읽으면 `limit_known: false`로 두어 판정에서 한도 조건을 "미확인"으로 표시한다(제외하지 않음). → Task 7 테스트.
3. **월 부담 상한은 있는데 자기자금이 없다 / 자기자금 ≥ 보증금** — 전자는 계산 시작점이 없으므로 Tool 호출 전 되묻는다. 후자는 대출 필요액 0원 → 대출 없이 충족으로 판정한다(음수 금액 금지). → Task 6·7 테스트.
4. **LLM 키 또는 공공데이터 키 누락** — `/api/chat`이 500이 아니라 `error.code`와 설정 안내를 돌려주고, 실거래가 키가 없으면 재계획하지 않고 바로 안내한다(다시 해도 결과가 같음). → Task 8·9 테스트.
5. **로깅 구독자 실패와 계획 시간 겹침 경계** — DB 쓰기가 실패해도 응답은 정상. 10:00–11:00과 11:00–12:00은 겹치지 않음, 시작 > 종료는 422. → Task 4·5 테스트.

---

## File Structure

```
AICorePJT/                            # 작업 루트(git 저장소 아님)
├─ .venv/                             # 공용 가상환경
├─ requirements/                      # 3회차 명세서 (읽기 전용)
├─ 1일차_FastAPI/                      # 스타터 코드 (읽기 전용 참고)
├─ RegLens/                           # 2회차 산출물, 별도 git 저장소 — 수정하지 않는다(색인 생성 스크립트만 실행)
└─ JeonsePlanner/                     # ★ 이 프로젝트 — 독립 git 저장소. 아래 경로는 모두 이 폴더 기준
JeonsePlanner/
├─ .gitignore                         # .env, .venv, *.db, __pycache__, .pytest_cache, .superpowers
├─ README.md
├─ docs/ planning.md tool-spec.md agent-design.md api-spec.md verification.md
├─ backend/
│  ├─ requirements.txt requirements-dev.txt .env.example
│  ├─ scripts/check_apis.py           # Task 1
│  ├─ scripts/seed_reglens.py         # Task 11: RegLens 색인 생성(대출 관련 항목 본문)
│  ├─ app/
│  │  ├─ config.py  main.py  schemas.py
│  │  ├─ domain/  regions.py  money.py           # 서울 25구 법정동코드·인접 구, 금액 변환/표시
│  │  ├─ tools/   base.py molit.py finlife.py ecos.py regulation.py registry.py
│  │  ├─ events/  bus.py
│  │  ├─ agent/   state.py llm.py analyze.py planning.py judge.py respond.py graph.py
│  │  ├─ logging_agent/ agent.py  (inspector.py — 심화)
│  │  ├─ store/   db.py plans.py logs.py
│  │  └─ api/     chat.py plans.py logs.py health.py
│  └─ tests/
└─ frontend/ index.html plans.html logs.html style.css api.js chat.js plans.js logs.js
```

실행(모두 `JeonsePlanner/` 기준, 파이썬은 `../.venv`): `cd backend; python -m pytest -q`, `uvicorn app.main:app --reload`(8000), `cd frontend; python -m http.server 5500`.

---

### Task 1: 골격·설정 + 외부 API 실호출 확인 (기획 검증 게이트)

**Files:** Create `.gitignore`, `backend/requirements*.txt`, `backend/.env.example`, `backend/app/__init__.py`, `app/config.py`, `backend/scripts/check_apis.py`, `backend/tests/conftest.py`, `tests/test_config.py`, `docs/planning.md`

**Interfaces:**
- Produces: `Settings`(frozen dataclass): `gms_key: str|None`, `gms_base_url: str`, `chat_model: str`, `fast_model: str`, `embedding_model: str`, `data_go_kr_key`, `fss_finlife_key`, `ecos_key: str|None`, `max_replan: int = 3`, `db_path: str`, `reglens_chroma_dir: Path`. `get_settings() -> Settings`(호출마다 env 재읽기).

- [ ] **Step 1:** `git init`, `.gitignore`, requirements 작성 후 `pip install -r backend/requirements.txt -r backend/requirements-dev.txt`.
- [ ] **Step 2: 실패 테스트**
```python
def test_defaults(monkeypatch):
    for k in ["MAX_REPLAN", "GMS_KEY", "CHAT_MODEL"]: monkeypatch.delenv(k, raising=False)
    s = get_settings()
    assert s.max_replan == 3 and s.gms_key is None and s.chat_model == "gpt-6.1-sol"

def test_override(monkeypatch):
    monkeypatch.setenv("MAX_REPLAN", "1"); assert get_settings().max_replan == 1
```
- [ ] **Step 3:** `python -m pytest tests/test_config.py -v` → FAIL. **Step 4:** `config.py` 구현 → PASS.
- [ ] **Step 5:** `scripts/check_apis.py` — 키 값 출력 없이 각 항목 `OK/FAIL + 핵심 필드`:
  1. 실거래가: `LAWD_CD=11440`(마포구), `DEAL_YMD`=직전 달 → 건수와 첫 건의 아파트명·보증금·월세·전용면적·계약일. **응답이 XML인지 JSON인지와 실제 필드명을 출력**(Task 2가 이 결과를 따른다).
  2. 금감원: `topFinGrpNo=020000`, `pageNo=1` → baseList 건수, 첫 상품의 `kor_co_nm`·`fin_prdt_nm`·`loan_lmt`, optionList의 `rpay_type_nm`·`lend_rate_type_nm`·`lend_rate_min`·`lend_rate_max`.
  3. ECOS: `722Y001/M/{12개월 전}/{이번 달}/0101000` → 최신 기준금리와 시점.
  4. GMS LLM 1회(`"ping"`), `bind_tools`에 더미 Tool 넘겨 `tool_calls` 생성 여부.
  5. 빈 결과 케이스: 실거래가에 존재하지 않는 `LAWD_CD=99999`, 금감원 `topFinGrpNo=999999` 응답 원문 구조(실패 코드 매핑 근거).
- [ ] **Step 6:** 실행해 모두 OK 확인. `docs/planning.md`에 도메인 확정 근거 표(위), 실제 응답 필드 대조표, 각 포털에서 확인한 호출 한도·이용 조건, 대표 요청 3개와 "LLM만으로 틀리는 점"을 기록. **하나라도 막히면 강사 확인 후 영화 팩 전환 여부 결정.**
- [ ] **Step 7:** Commit `chore: scaffold backend and verify external APIs`.

---

### Task 2: Tool 공통 계약 + 지역·금액 유틸 + 실거래가 Tool (F3001, F3002)

**Files:** Create `tools/__init__.py`, `tools/base.py`, `domain/__init__.py`, `domain/regions.py`, `domain/money.py`, `tools/molit.py`, `tests/test_tools_base.py`, `tests/test_domain.py`, `tests/test_molit.py`

**Interfaces:**
- `tools/base.py`: `ok(data)`, `fail(code, message)`, `class ErrorCode(str, Enum)`, `@dataclass Tool(name, description, parameters: dict, func, kind: Literal["external","local"])`, `Tool.run(**kwargs) -> dict`(TypeError→BAD_ARGUMENT, Exception→UPSTREAM_ERROR).
- `domain/regions.py`: `SEOUL_GU: dict[str, str]`(구 이름 → 5자리 법정동코드, 25개 전부), `ADJACENT_GU: dict[str, list[str]]`, `to_lawd_cd(name: str) -> str | None`("마포", "마포구" 모두 허용).
- `domain/money.py`: `manwon_to_won(text: str) -> int | None`("30,000" → 300_000_000, 빈값 → None), `format_won(won: int) -> str`(300_000_000 → "3억 원", 120_000_000 → "1억 2,000만 원").
- `tools/molit.py`: `search_jeonse_deals(gu: str, months: int = 3, deposit_max_won: int | None = None, area_min: float | None = None, today: date | None = None) -> dict`
  - data: `{"gu", "lawd_cd", "period": ["YYYYMM", "YYYYMM"], "estimated": bool, "note": str, "deals": [{"deal_id", "apt_nm", "umd_nm", "area_m2": float, "floor": int|None, "deposit_won": int, "contract_date": "YYYY-MM-DD", "build_year": int|None}]}`
  - 월세(`monthlyRent` > 0) 제외, 보증금 비어 있는 건 제외(채우지 않음). 같은 (아파트, 동, 전용면적 소수 첫째 자리)는 최신 계약 1건으로 합치고 최신순 최대 20건.
  - `deal_id = f"{lawd_cd}:{apt_nm}:{area_m2}:{contract_date}"` — 다음 단계·저장 계획이 이 값을 참조.
  - 기간: 이번 달 포함 `months`개월. 이번 달 결과가 0건이면 `estimated=True`, `note="이번 달 신고분이 아직 없어 직전 달까지 조회했습니다"`. 항상 `note`에 "실거래 기준(현재 매물 아님)" 포함.
  - 알 수 없는 구 → `BAD_ARGUMENT`, 키 없음 → `INVALID_KEY`, 전 기간 0건 → `NO_DATA`, 네트워크 → `UPSTREAM_ERROR`.
  - 응답 파싱은 Task 1에서 확인한 형식(XML이면 `xml.etree.ElementTree`)을 따른다.

- [ ] **Step 1: 실패 테스트**(`requests.get` monkeypatch, Task 1에서 저장한 실제 응답 샘플을 `tests/fixtures/molit_mapo.xml|json`으로 사용)
```python
def test_tool_run_never_raises():
    t = Tool("x", "d", {}, lambda: 1/0, "external")
    assert t.run()["error"]["code"] == "UPSTREAM_ERROR"
    assert t.run(bad=1)["error"]["code"] == "BAD_ARGUMENT"

def test_money():
    assert manwon_to_won("30,000") == 300_000_000 and manwon_to_won("") is None
    assert format_won(120_000_000) == "1억 2,000만 원"

def test_region():
    assert to_lawd_cd("마포") == to_lawd_cd("마포구") == "11440"
    assert len(SEOUL_GU) == 25 and "서대문구" in ADJACENT_GU["마포구"]

def test_jeonse_excludes_monthly_rent_and_caps_deposit(fake_molit):
    d = search_jeonse_deals("마포구", deposit_max_won=300_000_000, today=date(2026, 11, 19))["data"]
    assert all(x["deposit_won"] <= 300_000_000 for x in d["deals"])
    assert "실거래" in d["note"]

def test_empty_current_month_is_estimated(fake_molit_current_month_empty):
    assert search_jeonse_deals("마포구", today=date(2026, 11, 19))["data"]["estimated"] is True

def test_unknown_gu_and_missing_key(monkeypatch):
    assert search_jeonse_deals("판교구")["error"]["code"] == "BAD_ARGUMENT"
    monkeypatch.delenv("DATA_GO_KR_KEY", raising=False)
    assert search_jeonse_deals("마포구")["error"]["code"] == "INVALID_KEY"

def test_upstream_error_hides_url(fake_timeout):
    m = search_jeonse_deals("마포구")["error"]["message"]
    assert "http" not in m and "serviceKey" not in m
```
- [ ] **Step 2:** FAIL 확인. **Step 3:** 구현(스타터 `../1일차_FastAPI/tools_start.py` ①② 구조 이식). **Step 4:** PASS.
- [ ] **Step 5:** Commit `feat(tools): tool contract, region/money utils, MOLIT jeonse tool`.

---

### Task 3: 대출 상품 Tool + 기준금리 Tool + 레지스트리 (F3001, F3003, F3004)

**Files:** Create `tools/finlife.py`, `tools/ecos.py`, `tools/registry.py`, `tests/test_finlife.py`, `tests/test_ecos.py`, `tests/test_registry.py`

**Interfaces:**
- `get_jeonse_loan_products(fin_group: Literal["bank", "insurance"] = "bank") -> dict` (`bank`=`020000`, `insurance`=`050000`; 전 페이지 순회)
  - data: `{"fin_group", "disclosed_month": str|None, "products": [{"product_id": f"{fin_co_no}:{fin_prdt_cd}:{rpay_type}:{rate_type}", "company", "name", "repay_type": str, "rate_type": str, "rate_min": float, "rate_max": float, "limit_text": str, "early_repay_fee": str|None, "join_way": str|None}]}` — optionList 1행 = product 1건.
  - `lend_rate_max`가 비어 있는 옵션은 product에 넣지 않고 `excluded: [{"name", "reason_code": "NO_RATE"}]`로 반환(값을 채우지 않음). 전부 비면 `NO_RATE`.
- `get_base_rate(months: int = 12, today: date | None = None) -> dict` → data `{"latest": {"month": "YYYY-MM", "rate": float}, "series": [{"month", "rate"}], "changed_recently": bool}`(최근 3개월 내 변동 여부). 결과 없음 → `NO_DATA`.
- `registry.py`: `TOOLS: dict[str, Tool]` = `search_jeonse_deals`, `get_jeonse_loan_products`, `get_base_rate`(모두 external). `catalog() -> list[dict]`(name/description/parameters만), `run_tool(name, args) -> dict`(없는 이름 → BAD_ARGUMENT). Task 11에서 `search_regulations`(local)를 추가.
- description은 "언제 쓰는지": 예) `get_base_rate` — "추천 결과와 함께 현재 금리 환경(기준금리와 최근 변동)을 보여 줄 때 부른다. 개별 상품 금리를 알려 주지 않는다."

- [ ] **Step 1: 실패 테스트**
```python
def test_products_flatten_options(fake_finlife):
    p = get_jeonse_loan_products()["data"]["products"][0]
    assert {"product_id", "rate_min", "rate_max", "repay_type", "limit_text"} <= set(p)

def test_option_without_max_rate_is_excluded_not_filled(fake_finlife_missing_rate):
    d = get_jeonse_loan_products()["data"]
    assert all(p["rate_max"] is not None for p in d["products"])
    assert d["excluded"][0]["reason_code"] == "NO_RATE"

def test_base_rate_latest(fake_ecos):
    assert get_base_rate(today=date(2026, 11, 19))["data"]["latest"]["rate"] == 2.5

def test_catalog_three_external_tools():
    assert {c["name"] for c in catalog()} == {"search_jeonse_deals", "get_jeonse_loan_products", "get_base_rate"}

def test_run_unknown_tool():
    assert run_tool("nope", {})["error"]["code"] == "BAD_ARGUMENT"
```
- [ ] **Step 2:** FAIL. **Step 3:** 구현. **Step 4:** PASS.
- [ ] **Step 5:** `python -m app.tools.registry` — 카탈로그 + Tool별 정상/실패(키 없음, 잘못된 입력, 결과 없음) 1회씩 출력(검증 4.1 캡처).
- [ ] **Step 6:** Commit `feat(tools): FSS loan products, ECOS base rate, registry`.

---

### Task 4: SQLite 저장소 — 계획 + 실행 로그 (F3013~F3016 데이터층)

**Files:** Create `store/__init__.py`, `store/db.py`, `store/plans.py`, `store/logs.py`, `tests/test_store_plans.py`, `tests/test_store_logs.py`

**Interfaces:**
- `db.connect(path) -> sqlite3.Connection`(`row_factory=Row`, `check_same_thread=False`), `db.init_db(conn)`.
- `plans(id PK, title TEXT NOT NULL, gu TEXT, apt_nm TEXT, deal_id TEXT, deposit_won INTEGER, product_id TEXT, product_name TEXT, loan_won INTEGER, monthly_interest_won INTEGER, schedule_date TEXT NOT NULL, start_time TEXT, end_time TEXT, memo TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)` — 계획의 날짜는 "대출 상담·매물 확인 일정".
- `run_events(id PK, session_id TEXT NOT NULL, seq INTEGER NOT NULL, ts TEXT NOT NULL, type TEXT NOT NULL, step TEXT, payload TEXT NOT NULL)` + 인덱스 `(session_id, seq)`.
- `PlanRepo`: `create(data) -> tuple[dict, list[dict]]`(저장된 계획, 겹치는 계획), `list()`, `get(id)`, `update(id, data) -> tuple[dict|None, list[dict]]`, `delete(id) -> bool`, `find_overlaps(schedule_date, start, end, exclude_id=None)`. 겹침: 같은 날짜, 양쪽 시각이 모두 있고 `a.start < b.end and b.start < a.end`.
- `LogRepo`: `append(session_id, type, step, payload: dict, ts)`, `list_sessions() -> [{"session_id","started_at","ended_at","event_count","replans"}]`, `get_session(id)`(seq 순), `delete_session(id) -> bool`. **update 없음.**

- [ ] **Step 1: 실패 테스트**
```python
def test_overlap_reported_but_saved(repo):
    repo.create(plan("2026-11-21", "10:00", "11:30"))
    saved, overlaps = repo.create(plan("2026-11-21", "11:00", "12:00"))
    assert saved["id"] and len(overlaps) == 1

def test_touching_boundary_no_overlap(repo):
    repo.create(plan("2026-11-21", "10:00", "11:00"))
    assert repo.create(plan("2026-11-21", "11:00", "12:00"))[1] == []

def test_update_excludes_self(repo): ...
def test_created_and_updated_at(repo): ...

def test_logs_ordered_isolated(logs):
    logs.append("s1", "step_start", "analyze", {}, "t1"); logs.append("s2", "step_start", "analyze", {}, "t1")
    logs.append("s1", "step_end", "analyze", {"intent": "plan"}, "t2")
    assert [e["seq"] for e in logs.get_session("s1")] == [1, 2] and len(logs.get_session("s2")) == 1

def test_no_update_on_logs():
    assert not hasattr(LogRepo, "update")
```
- [ ] **Step 2:** FAIL. **Step 3:** 구현(1일차 `app/store.py` 메모리 저장소를 SQLite로 교체). **Step 4:** PASS.
- [ ] **Step 5:** Commit `feat(store): sqlite repos for plans and run logs`.

---

### Task 5: 이벤트 버스 + 로깅 서브 Agent (F3012 계약, F3013)

**Files:** Create `events/__init__.py`, `events/bus.py`, `logging_agent/__init__.py`, `logging_agent/agent.py`, `tests/test_bus.py`, `tests/test_logging_agent.py`

**Interfaces:**
- `@dataclass Event(session_id, type, step: str|None, payload: dict, ts: str)`; type ∈ `step_start|step_end|tool_call|tool_result|decision|replan|error`.
- payload 규약: `step_end(analyze)` → `{"intent","reason","conditions","missing"}`; `tool_call` → `{"tool","args","call_id","planned": bool}`; `tool_result` → `{"tool","call_id","ok","error_code","elapsed_ms","summary"}`(원본 응답 금지, 요약만); `decision` → `{"what","choice","reason","by": "llm"|"rule"}`; `replan` → `{"round","reason","strategy"}`.
- `EventBus.subscribe(handler) -> unsubscribe`, `EventBus.publish(event)` — 구독자 예외 삼킴, 구독자 0명 정상.
- `LoggingAgent(repo)`: `handle(event)`(실패 시 `self.failures += 1`), `attach(bus) -> unsubscribe`. LLM import 금지.

- [ ] **Step 1: 실패 테스트**
```python
def test_publish_without_subscribers(): EventBus().publish(ev("s1"))

def test_failing_subscriber_isolated():
    bus, got = EventBus(), []
    bus.subscribe(lambda e: 1/0); bus.subscribe(got.append); bus.publish(ev("s1"))
    assert len(got) == 1

def test_logging_agent_appends_in_order(log_repo): ...
def test_logging_agent_swallows_db_failure():
    a = LoggingAgent(BrokenRepo()); a.handle(ev("s1")); assert a.failures == 1

def test_logging_agent_has_no_llm_import():
    src = Path(logging_agent.agent.__file__).read_text(encoding="utf-8")
    assert "langchain" not in src and "openai" not in src
```
- [ ] **Step 2:** FAIL. **Step 3:** 구현. **Step 4:** PASS.
- [ ] **Step 5:** Commit `feat(events): event bus and logging sub-agent`.

---

### Task 6: 요청 분석 + 조건 병합 (F3005, F3010)

**Files:** Create `agent/__init__.py`, `agent/state.py`, `agent/llm.py`, `agent/analyze.py`, `tests/test_analyze.py`

**Interfaces:**
- `class Conditions(BaseModel)` — 모두 기본 None:
  - 기준: `gu: str|None`(서울 구 이름)
  - 선호: `area_min_m2: float|None`, `apt_nm: str|None`, `repay_type: Literal["만기일시상환","분할상환"]|None`
  - 제약: `deposit_max_won: int|None`, `own_funds_won: int|None`, `monthly_cap_won: int|None`
- `class Analysis(BaseModel)`: `intent: Literal["plan", "regulation", "other"]`, `reason: str`, `conditions: Conditions`(이번 메시지에서 새로 말한 값만), `question: str|None`(regulation일 때 검색할 질문).
- `agent/llm.py`: `class LLMKeyMissing(Exception)`, `get_chat_model(settings, fast: bool = False) -> ChatOpenAI`(키 없으면 LLMKeyMissing).
- `analyze(message, prev: Conditions|None, llm) -> Analysis` — `llm.with_structured_output(Analysis)`, fast 모델. 프롬프트 규칙: "말하지 않은 값은 null", "금액은 원 단위 정수(3억 → 300000000, 8천 → 80000000)", "'20평'은 전용 약 66㎡로 환산하지 말고 null로 두고 평수를 reason에 적는다"(환산 기준이 공급/전용 중 무엇인지 알 수 없음), "서울 외 지역은 gu=null".
- `merge_conditions(prev, new) -> Conditions` — None 아닌 필드만 덮어씀.
- `missing_for_plan(c) -> list[str]` — `gu` 없음 → `"gu"`; `monthly_cap_won` 있고 `own_funds_won` 없음 → `"own_funds_won"`; `gu`가 `SEOUL_GU`에 없음 → `"gu_unsupported"`.

- [ ] **Step 1: 실패 테스트**(가짜 구조화 LLM)
```python
def test_merge_keeps_unchanged():
    prev = Conditions(gu="마포구", deposit_max_won=300_000_000, own_funds_won=80_000_000, monthly_cap_won=1_000_000)
    m = merge_conditions(prev, Conditions(gu="서대문구"))
    assert m.gu == "서대문구" and m.deposit_max_won == 300_000_000

def test_cap_without_own_funds_needs_clarify():
    assert missing_for_plan(Conditions(gu="마포구", monthly_cap_won=1_000_000)) == ["own_funds_won"]

def test_non_seoul_unsupported():
    assert "gu_unsupported" in missing_for_plan(Conditions(gu="분당구"))

def test_analyze_uses_structured_output():
    llm = FakeStructuredLLM(Analysis(intent="plan", reason="전세 대출 계획", conditions=Conditions(gu="마포구")))
    assert analyze("마포구 전세", None, llm).intent == "plan"
```
- [ ] **Step 2:** FAIL. **Step 3:** 구현. **Step 4:** PASS.
- [ ] **Step 5:** 실키로 "마포구에서 전세 3억 이하, 자기자금 8천, 월 이자 100만 원 이하" 분석 → `gu=마포구, deposit_max_won=300000000, own_funds_won=80000000, monthly_cap_won=1000000`, 나머지 null 확인 후 출력을 `docs/verification.md` 4.2에 기록.
- [ ] **Step 6:** Commit `feat(agent): request analysis and condition merge`.

---

### Task 7: 작업 계획 + 제약 판단 (F3006, F3008, F3009 전략)

**Files:** Create `agent/planning.py`, `agent/judge.py`, `tests/test_planning.py`, `tests/test_judge.py`

**Interfaces:**
- `@dataclass Step(tool: str, args: dict, fixed: list[str])`.
- `build_plan(c: Conditions, round: int) -> list[Step]` (intent plan 전용, 순수 규칙):

  | round | search_jeonse_deals | get_jeonse_loan_products | 비고 |
  |---|---|---|---|
  | 0 | `gu=c.gu, months=3` | `fin_group="bank"` | + `get_base_rate()` |
  | 1 | `months=6` | (캐시) | 기간 확대 |
  | 2 | `ADJACENT_GU[c.gu]` 각각 `months=6` | (캐시) | 인접 구 |
  | 3 | (캐시) | `fin_group="insurance"` 추가 | 금융권 확대 |

  모든 단계에 `deposit_max_won`, `area_min_m2`를 전달하고 `fixed`에 사용자 조건 인자명을 표시. round ≥ 1은 이미 캐시에 있는 호출을 계획에 넣지 않는다.
- `parse_limit(limit_text: str) -> tuple[float|None, int|None]` — `(\d+)\s*%` → 비율(0.8), `최대\s*([\d,.]+)\s*(억|천만|만)\s*원?` → 원 단위. 못 읽으면 None.
- `monthly_interest(loan_won: int, annual_rate_pct: float) -> int` — `round(loan × rate/100 / 12)`.
- `max_loan_for_cap(monthly_cap_won: int, annual_rate_pct: float) -> int` — `floor(cap × 12 / (rate/100))`.
- `evaluate(deals, products, c) -> tuple[list[dict], list[dict], dict]` → `(fits, excluded, criteria)`:
  - 대출 필요액 `loan = max(0, deposit − own_funds)`. `own_funds` 없으면 `loan = deposit`로 계산하되 `criteria["own_funds_assumed_zero"]=True`로 밝힌다(monthly_cap 없는 경우만 가능 — cap 있으면 analyze 단계에서 이미 되물음).
  - `loan == 0` → 그 매물은 "대출 불필요"로 fit(상품 없이).
  - 상품 필터: `c.repay_type` 지정 시 일치하는 것만. 월 부담 계산은 **만기일시상환만**(원리금 계산에 필요한 상환 기간을 API가 주지 않음); 분할상환 상품은 `excluded`에 `reason_code="NO_TERM"`으로 남긴다.
  - 조합 판정: 한도 비율/최대액을 읽었으면 `loan ≤ deposit × ratio` 및 `loan ≤ max_won`, 아니면 `limit_known=False`로 통과. 월 이자(최고 금리 기준) `≤ monthly_cap_won`(없으면 통과).
  - fits 항목: `{"deal_id","apt_nm","umd_nm","area_m2","deposit_won","contract_date","product_id","company","product_name","rate_min","rate_max","loan_won","monthly_interest_max_won","monthly_interest_min_won","limit_known": bool}` — 매물별로 월 이자(최고 금리)가 가장 낮은 상품 1개만 남기고 매물 기준 최대 5건, 월 이자 오름차순.
  - excluded: `{"target","reason_code","reason"}` — `OVER_CAP`(월 부담 초과), `OVER_LIMIT`(한도 초과), `NO_TERM`, `NO_RATE`.
  - criteria: `{"rate_basis": "공시 최고 금리", "own_funds_won", "monthly_cap_won", "max_loan_at_best_rate_won", "max_deposit_won"}` — 가장 낮은 `rate_max` 상품 기준 역산값 = `own_funds + max_loan_for_cap(...)`. **실제 개인 금리·한도는 계산하지 않는다.**

- [ ] **Step 1: 실패 테스트**
```python
def test_interest_and_backcalc():
    assert monthly_interest(220_000_000, 4.8) == 880_000
    assert max_loan_for_cap(1_000_000, 4.8) == 250_000_000

def test_parse_limit():
    assert parse_limit("임차보증금의 80% 이내, 최대 2억원") == (0.8, 200_000_000)
    assert parse_limit("심사 후 결정") == (None, None)

def test_evaluate_fit_overcap_and_unknown_limit():
    c = Conditions(gu="마포구", own_funds_won=80_000_000, monthly_cap_won=1_000_000)
    deals = [deal("A", 300_000_000), deal("B", 500_000_000)]
    prods = [prod("P1", rate_max=4.8, limit="심사 후 결정")]
    fits, excl, crit = evaluate(deals, prods, c)
    assert [f["deal_id"] for f in fits] == ["A"] and fits[0]["limit_known"] is False
    assert excl[0]["reason_code"] == "OVER_CAP"
    assert crit["max_deposit_won"] == 80_000_000 + 250_000_000

def test_own_funds_cover_deposit_no_loan():
    fits, _, _ = evaluate([deal("A", 50_000_000)], [], Conditions(gu="마포구", own_funds_won=80_000_000))
    assert fits[0]["loan_won"] == 0

def test_installment_product_excluded_no_term(): ...
def test_over_limit_ratio(): ...  # loan 2.6억, deposit 3억, 80% → OVER_LIMIT

def test_plan_rounds():
    c = Conditions(gu="마포구", deposit_max_won=300_000_000)
    assert [s.tool for s in build_plan(c, 0)] == ["search_jeonse_deals", "get_jeonse_loan_products", "get_base_rate"]
    assert build_plan(c, 1)[0].args["months"] == 6
    assert {s.args["gu"] for s in build_plan(c, 2)} == set(ADJACENT_GU["마포구"])
    assert build_plan(c, 3)[-1].args == {"fin_group": "insurance"}
    assert "deposit_max_won" in build_plan(c, 0)[0].fixed
```
- [ ] **Step 2:** FAIL. **Step 3:** 구현. **Step 4:** PASS.
- [ ] **Step 5:** Commit `feat(agent): rule-based planning and loan constraint judge`.

---

### Task 8: LangGraph 메인 Agent 루프 (F3007, F3009, F3010, F3011, F3012)

**Files:** Create `agent/respond.py`, `agent/graph.py`, `tests/test_graph.py`

**Interfaces:**
- Consumes: `run_tool`(Task 3), `EventBus`/`Event`(5), `analyze`/`merge_conditions`/`missing_for_plan`(6), `build_plan`/`evaluate`(7).
- `class PlannerState(TypedDict)`: `session_id, message, conditions: dict, intent, intent_reason, missing: list[str], plan: list[dict], tool_cache: dict[str, dict]`(키 `f"{tool}:{json.dumps(args, sort_keys=True, ensure_ascii=False)}"`)`, deals, products, base_rate, fits, excluded, criteria, replan_round: int, stop_reason: str|None, answer: dict, history: list[dict]`(최근 5턴 `{"user","summary"}`만, Tool 원본 미보관).
- `build_graph(llm_fast, llm_chat, bus, settings, tool_runner=run_tool, checkpointer=None)`:
  - 노드 `analyze → (route) → plan → execute → judge → (route) → respond`, `regulation` intent는 `analyze → rag → respond`(Task 11 전까지 rag 노드는 "아직 지원하지 않는 질문" 응답).
  - route after analyze: `other` 또는 `missing` 있음 → respond.
  - route after judge: fits 있음 → respond; fits 없음 & `replan_round < max_replan` & 재시도 의미 있음 → plan(round+1, `replan` 이벤트 + `decision(by="rule")`); round == max → `stop_reason="REPLAN_LIMIT"`.
  - 재시도 무의미(즉시 respond): `search_jeonse_deals` 또는 `get_jeonse_loan_products`가 `INVALID_KEY`/`UPSTREAM_ERROR` → `stop_reason="TOOL_UNAVAILABLE"`. `get_base_rate` 실패는 보조 정보이므로 기록만 하고 계속(F3007).
  - execute: 캐시에 있으면 미호출. 인접 구 중 일부 실패는 기록 후 나머지 진행.
- `compose_answer(state) -> dict`: `{"text", "recommendations": fits, "excluded", "criteria", "base_rate", "evidence": [{"tool","summary"}], "data_notes": [molit note 등], "clarify": missing, "stop_reason", "disclaimer": DISCLAIMER|None}`. plan intent면 `disclaimer` 항상 포함. 텍스트는 템플릿: 추천마다 "○○아파트(○○동, 84.9㎡) 최근 전세 3억 원(2026-10 계약) — ○○은행 ○○대출, 대출 2억 2,000만 원, 월 이자 최대 88만 원(최고 금리 4.8%)". 상한 도달 시 "월 이자 100만 원 기준 최저 최고금리 상품으로 보증금 3억 3,000만 원까지 가능합니다. 상한이나 자기자금을 조정할까요?". `other`는 fast LLM이 사용법 안내 1~2문장.
- `run_turn(graph, session_id, message) -> dict` — `thread_id=session_id`, 반환에 `conditions` 포함.

- [ ] **Step 1: 실패 테스트**(가짜 LLM + 호출을 기록하는 가짜 `tool_runner` + `MemorySaver`)
```python
def test_happy_path(graph_factory):
    g, calls, events = graph_factory(analysis=plan_req(), deals=[deal("A", 300_000_000)], rate_max=4.8)
    res = run_turn(g, "s1", "마포구 전세 3억, 자기자금 8천, 월 100만")
    assert res["recommendations"][0]["monthly_interest_max_won"] == 880_000
    assert res["disclaimer"]
    end = next(e for e in events if e.type == "step_end" and e.step == "analyze")
    assert {"intent", "reason"} <= set(end.payload)
    assert any(e.type == "tool_result" and "elapsed_ms" in e.payload for e in events)

def test_greeting_no_tools(graph_factory): ...           # calls == [] and disclaimer is None
def test_clarify_missing_own_funds(graph_factory): ...   # clarify == ["own_funds_won"], calls == []

def test_replan_reuses_cache_and_hits_limit(graph_factory):
    g, calls, events = graph_factory(analysis=plan_req(monthly_cap_won=100_000), deals="all_expensive")
    res = run_turn(g, "s1", "...")
    assert res["stop_reason"] == "REPLAN_LIMIT"
    assert sum(e.type == "replan" for e in events) == 3
    keys = [json.dumps(c, sort_keys=True) for c in calls]
    assert len(keys) == len(set(keys))
    assert res["criteria"]["max_deposit_won"] > 0

def test_base_rate_failure_continues(graph_factory): ...
def test_invalid_key_stops_without_replan(graph_factory): ...

def test_followup_changes_only_gu(graph_factory):
    g, _, _ = graph_factory(analyses=[plan_req(gu="마포구", deposit_max_won=300_000_000), plan_req_only(gu="서대문구")])
    run_turn(g, "s1", "first"); res = run_turn(g, "s1", "서대문구로 바꿔줘")
    assert res["conditions"]["gu"] == "서대문구" and res["conditions"]["deposit_max_won"] == 300_000_000

def test_runs_without_logging_subscriber(graph_factory): ...
```
- [ ] **Step 2:** FAIL. **Step 3:** 구현. **Step 4:** PASS.
- [ ] **Step 5:** `graph.get_graph().draw_mermaid()` 출력을 `docs/agent-design.md`에 붙인다.
- [ ] **Step 6:** Commit `feat(agent): langgraph main loop with replan and events`.

---

### Task 9: FastAPI 백엔드 (F3017, NF3002)

**Files:** Create `app/schemas.py`, `api/__init__.py`, `api/chat.py`, `api/plans.py`, `api/logs.py`, `api/health.py`, `app/main.py`, `tests/test_api.py`

**Interfaces:**
- `GET /api/health` → `{"llm_key","data_go_kr_key","fss_key","ecos_key","rag_index": bool}`(값 미노출).
- `POST /api/chat` `ChatRequest{session_id: str|None, message: str(1..500)}` → `ChatResponse{session_id, text, recommendations, excluded, criteria, base_rate, evidence, data_notes, clarify, stop_reason, disclaimer, sources: list[RagSource], conditions, steps: list[StepView], replans: int, error: ErrorView|None}`. `StepView{seq, type, step, tool, ok, error_code, elapsed_ms, round}` — 이번 턴 이벤트를 임시 구독으로 수집. LLM 키 없음 → 200 + `error={"code":"LLM_KEY_MISSING","message":"LLM API 키(GMS_KEY)가 설정되지 않았습니다. backend/.env를 확인하세요."}`. 기타 예외 → `error.code="INTERNAL"`, 일반 문구(상세는 서버 로그).
- `POST /api/plans` `PlanIn{title, gu?, apt_nm?, deal_id?, deposit_won?, product_id?, product_name?, loan_won?, monthly_interest_won?, schedule_date: date, start_time?: "HH:MM", end_time?: "HH:MM", memo?}`(start ≥ end → 422) → 201 `PlanSaved{plan: PlanOut, overlaps: list[PlanOut]}`; `GET /api/plans`, `GET/PUT/DELETE /api/plans/{id}`(PUT → `PlanSaved`).
- `GET /api/logs`, `GET /api/logs/{session_id}`, `DELETE /api/logs/{session_id}` — PUT/PATCH 없음.
- `main.py` lifespan: DB 연결·초기화, `EventBus`, `LoggingAgent.attach`, 그래프(키 없으면 지연 생성). CORS `http://localhost:5500`, `http://127.0.0.1:5500`. 테스트는 `dependency_overrides`로 가짜 그래프·`:memory:` DB.

- [ ] **Step 1: 실패 테스트**
```python
def test_plan_crud_overlap(client): ...         # 겹침 알림 + PUT + DELETE 204
def test_plan_start_after_end_422(client): ...
def test_logs_no_update_route(client):
    assert client.put("/api/logs/s1", json={}).status_code == 405
def test_chat_creates_session_log(client_fake_graph): ...
def test_chat_without_llm_key(client, monkeypatch):
    monkeypatch.delenv("GMS_KEY", raising=False)
    r = client.post("/api/chat", json={"message": "hi"})
    assert r.status_code == 200 and r.json()["error"]["code"] == "LLM_KEY_MISSING"
def test_internal_error_not_leaked(client_crashing_graph):
    body = client_crashing_graph.post("/api/chat", json={"message": "x"}).text
    assert "Traceback" not in body and "serviceKey" not in body
def test_health_has_no_values(client): ...
```
- [ ] **Step 2:** FAIL. **Step 3:** 구현(1일차 `app/api/plans.py` 라우터 구조 재사용). **Step 4:** PASS.
- [ ] **Step 5:** `/docs` 화면에서 chat·plans·logs 경로 그룹 확인(캡처 → verification 4.5).
- [ ] **Step 6:** Commit `feat(api): chat, plans, logs endpoints`.

---

### Task 10: 프론트엔드 — 대화·계획·로그 화면 (F3018, F3019, F3016 반영)

**Files:** Create `frontend/index.html`, `plans.html`, `logs.html`, `style.css`, `api.js`, `chat.js`, `plans.js`, `logs.js`

**Interfaces / 화면 규칙:**
- `api.js`: `API_BASE = "http://localhost:8000"`, `apiFetch(path, opts) -> {ok, data, error}`(네트워크 실패 → `NETWORK` + "서버에 연결할 수 없습니다.").
- 대화 화면: 세션 ID `sessionStorage`(try/catch). 전송 중 "처리 중…" + 버튼 비활성. 응답 카드 = 추천 표(매물·보증금·상품·대출액·월 이자 최소~최대·한도 확인 여부 배지) / 판단 기준(최고 금리 기준, 역산한 최대 보증금) / 기준금리 보조 정보 / 데이터 안내(실거래 기준·추정 여부) / 제외 목록(사유) / **면책 문구 고정 표시**. 추천 행마다 "상담 일정 저장" → 날짜·시작·종료 입력 후 `POST /api/plans`, 겹침이 있으면 겹친 계획 표시.
- 실행 과정 패널: steps를 seq 순 타임라인, Tool 실패 빨간 배지 + error_code, `replan`은 "재계획 N회차 — 전략" 구분선.
- 시작 시 `/api/health`: 키별 누락 배너("GMS_KEY가 없어 대화를 할 수 없습니다 — README 3절 참고", "공공데이터포털 키가 없어 실거래가를 조회할 수 없습니다" 등). 오류는 `error.message`만 표시.
- 계획 관리: 목록 + 인라인 수정(PUT)·삭제(확인 후 DELETE) → 즉시 재조회.
- 로그: 세션 목록(이벤트 수·재계획 수) → 상세(seq·type·step·payload) → 삭제. 수정 UI 없음.
- 사용자·외부 데이터 출력은 전부 `textContent`.

- [ ] **Step 1:** 구현.
- [ ] **Step 2: 수동 검증**: ① 대표 요청 → 추천·면책·타임라인 ② 재계획 요청 → 구분선 ③ `ECOS_KEY` 제거 → 기준금리 Tool 실패 배지, 추천은 정상 ④ `GMS_KEY` 제거 → 배너 ⑤ 일정 저장(겹침 알림) → 계획 관리 수정·삭제 즉시 반영 ⑥ 로그 목록·상세·삭제. 캡처를 `docs/verification.md`에 첨부.
- [ ] **Step 3:** Commit `feat(frontend): chat, plan and log screens`.

---

### Task 11: 심화 F3022 — RegLens 규정 검색 Tool

> 필수 F3001~F3019 완료 후. RegLens 폴더는 수정하지 않고, RegLens가 만든 Chroma 컬렉션(`reglens_meta` 249건, `reglens_docs`)을 **같은 임베딩 모델로 읽기 전용** 사용한다.

**Files:** Create `backend/scripts/seed_reglens.py`, `tools/regulation.py`, `tests/test_regulation.py`; Modify `tools/registry.py`, `agent/graph.py`(rag 노드), `agent/respond.py`, `frontend/chat.js`(근거 목록)

**Interfaces:**
- 색인 준비(1회, GMS_KEY 필요):
  1. `cd ../RegLens; python scripts/index_meta.py` → `../RegLens/data/chroma`에 `reglens_meta` 249건(경로가 ASCII라 이 위치. 출력에 표시된 경로를 `.env`의 `REGLENS_CHROMA_DIR`에 기록).
  2. `python backend/scripts/seed_reglens.py` — `sys.path`에 `../RegLens/`(프로젝트 폴더 기준, `Path(__file__)`로 계산)를 넣고 RegLens의 `Collector.collect_self_only(item)`를 아래 항목에 실행해 본문을 `reglens_docs`에 색인: `law:013704` 금융소비자 보호에 관한 법률, `law:014044` 같은 법 시행령, `adm:77048` 금융소비자 보호에 관한 감독규정, `adm:21829` 은행업감독규정, `law:009591` 한국주택금융공사법, `law:009656` 같은 법 시행령. 항목별 색인 청크 수를 출력.
- `search_regulations(question: str, k: int = 6) -> dict` (kind `local`):
  - 디렉터리 없음 또는 `reglens_meta` 0건 → `NO_INDEX`("규정 색인이 아직 없습니다").
  - ① `reglens_meta`에서 질문과 유사한 항목 3개 → ② `reglens_docs`에서 `{"item_id": {"$in": ids}}`, 현행 버전(`historical == False`)으로 Top-k → 결과가 0건이면 메타데이터 청크만 근거로 쓰고 `coverage="meta_only"`.
  - data: `{"coverage": "full"|"meta_only", "sources": [{"number","source_type","title","url","articles","text"}]}`. 질문이 비면 BAD_ARGUMENT.
  - description: "대출 관련 규정·소비자 권리(중도상환수수료, 설명의무, 청약철회 등)처럼 외부 공시 API로 확인할 수 없는 제도 질문일 때 부른다."
- rag 노드: `search_regulations` → chat 모델이 `[근거 N]` 인용 형식으로 답(근거에 없으면 "확인되지 않습니다"). 인용 번호 파싱은 RegLens `citations.cited_numbers`와 같은 정규식 `\[근거\s*([\d,\s]+)\]`을 `respond.py`에 둔다. 응답의 `sources`에는 인용된 근거만.

- [ ] **Step 1: 실패 테스트**(임시 디렉터리 Chroma + 가짜 임베딩)
```python
def test_no_index(tmp_path, monkeypatch):
    monkeypatch.setenv("REGLENS_CHROMA_DIR", str(tmp_path / "none"))
    assert search_regulations("중도상환수수료")["error"]["code"] == "NO_INDEX"

def test_meta_only_when_docs_missing(seeded_meta_only): 
    assert search_regulations("전세대출 설명의무")["data"]["coverage"] == "meta_only"

def test_sources_have_title_url(seeded_full):
    s = search_regulations("청약철회")["data"]["sources"][0]
    assert s["title"] and s["url"].startswith("https://www.law.go.kr/")

def test_graph_regulation_intent_calls_rag_only(graph_factory): ...  # 실거래가·상품 Tool 미호출
def test_answer_shows_only_cited_sources(): ...
```
- [ ] **Step 2:** FAIL. **Step 3:** 구현. **Step 4:** PASS.
- [ ] **Step 5:** 실키 확인 3건 → verification 4.6: "전세대출 중도상환수수료 규정이 있어?"(RAG 선택·근거·출처), 색인 폴더 이름을 바꿔 `NO_INDEX` 응답, "마포구 전세 3억"은 RAG 미선택.
- [ ] **Step 6:** Commit `feat(tools): RegLens regulation search tool`.

---

### Task 12: (선택) 심화 F3020 — 로깅 Agent 이상 징후 판정

**Files:** Create `logging_agent/inspector.py`, `tests/test_inspector.py`; Modify `store/db.py`(`run_verdicts(session_id PK, verdict, warnings, diagnosis, created_at)`), `store/logs.py`(`save_verdict`, `get_verdict`), `api/logs.py`(`GET /api/logs/{id}/verdict`), `agent/graph.py`(respond 전에 verdict를 state로 참조), `frontend/logs.js`

**Interfaces:**
- `inspect(events, max_replan) -> {"verdict": "normal"|"anomaly"|"undetermined", "warnings": [{"kind","detail"}]}` — LLM 없음. `REPEATED_CALL`(같은 tool+args 2회 이상), `EXCESSIVE_REPLAN`(replan 수 ≥ max_replan), `UNPLANNED_CALL`(`planned == False`), `plan` 단계 종료 이벤트 없음/0건 → `undetermined`.
- `diagnose(events, warnings, llm) -> str|None` — anomaly일 때만, 3문장 이내, 실패 시 None(판정 유지). 진단은 경고 수와 분리 저장.

- [ ] **Step 1:** 실패 테스트(세 이상 각각, 빈 로그 undetermined, 정상 로그에서 가짜 LLM 호출 0회, 진단 예외 시 판정 저장). **Step 2:** FAIL. **Step 3:** 구현. **Step 4:** PASS.
- [ ] **Step 5:** Commit `feat(logging): rule-based anomaly inspection`.

---

### Task 13: 산출물 문서 + 대표 시나리오 검증 (4장, 6장)

**Files:** Create `README.md`, `docs/tool-spec.md`, `docs/agent-design.md`, `docs/api-spec.md`, `docs/verification.md`; Modify `docs/planning.md`

- [ ] **Step 1:** 대표 요청을 실키로 실행하고 요청별 최종 응답·실행 로그(단계, Tool 이력, 재계획)·기대 vs 실제·원인/수정을 기록:
  1. 한 번에 충족: "마포구에서 전세 3억 이하, 자기자금 8천만 원, 월 이자 100만 원 이하"
  2. 재계획: "마포구 전세 2억 이하 84㎡ 이상, 자기자금 5천, 월 이자 50만 원 이하"(3개월 0건 → 기간 확대/인접 구)
  3. 상한 도달: "강남구 전세 2억 이하 84㎡ 이상, 자기자금 1천, 월 이자 30만 원 이하"
  4. Tool 실패: `ECOS_KEY` 제거 후 1번 요청(기준금리 실패, 추천은 정상)
  5. Tool 불필요: "안녕, 이거 어떻게 써?"
  6. 되묻기: "월 이자 80만 원 넘으면 안 돼, 마포구"(자기자금 없음)
  7. 후속: 1번 다음 "서대문구로 바꿔줘"
  8. (심화) "전세대출 중도상환수수료 규정 알려줘"
- [ ] **Step 2:** 1번 전체 실행 로그 JSON과 재계획 사례(2번) 로그 첨부.
- [ ] **Step 3:** `tool-spec.md`(Tool별 이름·설명·입출력·실패 코드·출처·호출 한도·약관·등록/확장 방법), `agent-design.md`(단계별 입출력, 계산식, 재계획 조건/상한, 이벤트 흐름, Memory 범위, mermaid), `api-spec.md`, README(개요, 실행, 필수/심화 구분, 키 발급·설정: 공공데이터포털 활용신청 → 금감원 finlife 인증키 → ECOS 인증키 → GMS, RegLens 색인 절차, 출처·이용 조건, 면책).
- [ ] **Step 4:** NF 점검: `git grep -nE "(serviceKey=|auth=[0-9a-f]{20}|GMS_KEY=.+)"` 0건, 대표 요청 처리 시간 측정 기록(목표 15초 이내), 4.9 점검 목록 체크.
- [ ] **Step 5:** `python -m pytest -q` 전체 PASS 확인 후 Commit `docs: deliverables and verification results`.

---

## 요구사항 → Task 매핑

| 요구사항 | Task |
|---|---|
| F3001 Tool 명세·등록 (외부/로컬 구분) | 2, 3, 11 |
| F3002 후보 조회(실거래 전세) | 2 |
| F3003 상세정보(대출 상품 금리·한도) | 3 |
| F3004 보조 정보(기준금리) | 3 |
| F3005 요청 분석 | 6 |
| F3006 작업 계획 | 7 |
| F3007 Tool 호출·통합 | 8 |
| F3008 제약 판단(최고 금리 기준 + 역산) | 7 |
| F3009 재계획(기간 → 인접 구 → 금융권, 상한 3) | 7, 8 |
| F3010 대화 맥락 | 6, 8 |
| F3011 최종 응답 + 면책 | 8, 10 |
| F3012 이벤트 발행 | 5, 8 |
| F3013 로그 저장 | 4, 5 |
| F3014 로그 조회·삭제 | 4, 9, 10 |
| F3015·F3016 계획 CRUD + 겹침 알림 | 4, 9, 10 |
| F3017 API 서버 | 9 |
| F3018·F3019 화면·실행 과정 표시 | 10 |
| F3022 RAG 검색 (심화, RegLens) | 11 |
| F3020 이상 징후 (심화, 선택) | 12 |
| NF3001~NF3007 | Global Constraints, 1, 9, 13 |
