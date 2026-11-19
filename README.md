# 전세자금 대출 플래너

서울 아파트 전세 실거래와 공시 대출 상품을 바탕으로 월 이자를 계산하고 상담 일정을 저장합니다. 대출 규정 질문에는 RegLens 색인에서 찾아 인용한 출처를 표시합니다.

- 필수 기능 F3001~F3019에는 외부 데이터 조회, 제약 판단과 재계획, 조건이 이어지는 대화, 상담 일정·실행 로그 관리가 포함됩니다.
- 선택한 심화 기능은 F3020 로그 이상 징후 판정과 F3022 RegLens 규정 검색입니다. F3021과 F3023은 선택하지 않았습니다.

## 실행

프로젝트 루트에서 Python 3.12 가상환경을 활성화한 뒤 설치합니다.

```sh
python -m pip install -r backend/requirements.txt -r backend/requirements-dev.txt
```

`backend/.env.example`을 `backend/.env`로 복사하고 필요한 인증값을 입력합니다. 발급한 인증값은 로컬에 보관합니다.

| 설정 | 발급·사용처 |
|---|---|
| `GMS_KEY` | SSAFY GMS에서 발급한 키로 요청 분석, 규정 답변·임베딩, 이상 징후 진단에 사용 |
| `DATA_GO_KR_KEY` | 아파트 전월세 실거래가 API 활용신청 승인 후 발급받은 일반 인증키. [공공데이터포털](https://www.data.go.kr/data/15126474/openapi.do) |
| `FSS_FINLIFE_KEY` | 금융상품한눈에 Open API의 전세자금대출상품 인증키. [금융감독원 금융상품한눈에](https://finlife.fss.or.kr/) |
| `ECOS_KEY` | 기준금리 조회용 Open API 인증키. [한국은행 ECOS](https://ecos.bok.or.kr/api/) |
| `LAW_OC` | RegLens 본문 색인용 인증값. [국가법령정보 공동활용 신청](https://open.law.go.kr/LSO/information/guide.do) |

백엔드와 프론트엔드는 터미널 두 개에서 실행합니다.

```sh
cd backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

```sh
python -m http.server 5500 --bind 127.0.0.1 --directory frontend
```

- 대화는 [로컬 웹 화면](http://127.0.0.1:5500/)을 열고, API는 [Swagger UI](http://127.0.0.1:8000/docs)에서 확인합니다.
- API 키와 응답 형식은 `backend`에서 `python scripts/check_apis.py`로 확인할 수 있습니다.
- 테스트는 `backend`에서 `python -m pytest -q`, 프로젝트 루트에서 `node --test frontend/tests/*.test.js`를 실행합니다.

## 규정 색인 준비

JeonsePlanner와 RegLens를 같은 상위 폴더에 둡니다. 두 프로젝트는 같은 Chroma 색인과 임베딩 모델을 사용합니다. 아래 명령은 공용 Python 가상환경에서 상위 폴더를 기준으로 실행합니다.

1. `JeonsePlanner/backend/requirements.txt`의 패키지를 설치하고 `JeonsePlanner/backend/.env`에 `GMS_KEY`를 설정합니다. 법령 본문을 수집하려면 법제처 Open API 인증값 `LAW_OC`도 설정합니다.
2. RegLens의 메타데이터 색인을 처음 만들 때는 `RegLens/.env`에도 `GMS_KEY`를 설정하고 `python RegLens/scripts/index_meta.py`를 실행합니다.
3. 색인 경로를 변경한 경우 두 프로젝트의 `REGLENS_CHROMA_DIR`에 같은 절대 경로를 설정합니다. 기본 색인 경로는 `RegLens/data/chroma`입니다. RegLens에서 임베딩 설정을 변경했다면 JeonsePlanner의 `EMBEDDING_MODEL`과 `GMS_BASE_URL`도 맞춥니다.
4. `python JeonsePlanner/backend/scripts/seed_reglens.py`를 실행합니다. 스크립트가 현재 본문 청크 수를 항목별로 표시합니다. 같은 색인에서 다시 실행하면 기존 청크를 재사용합니다.

메타데이터 색인이 없으면 규정 질문에 `NO_INDEX` 안내를 표시합니다. 본문을 찾지 못하면 검색된 항목의 목적·조문 제목 등 메타데이터로 답변 범위를 제한합니다.

## 문서

- 요구사항 정의서(`AI코어프로젝트_3회차_요구사항정의서.md`)는 이 저장소에 포함하지 않았습니다. 저장소 밖 `AICorePJT/requirements/` 폴더에 있으며, 기능 번호(F3001~F3023)와 4.x 점검 항목은 이 문서를 따릅니다.
- [기획 검증](docs/planning.md) · [Agent 설계](docs/agent-design.md) · [Tool 정의](docs/tool-spec.md) · [API 명세](docs/api-spec.md) · [검증 결과와 실행 샘플](docs/verification.md)

이 결과는 공개 실거래 및 금융상품 공시 자료로 계산한 참고 정보입니다. 실제 대출 가능 여부와 금리·한도는 금융회사 심사에 따라 달라집니다. 출처별 이용 조건은 [Tool 정의](docs/tool-spec.md)에 기록했습니다.
