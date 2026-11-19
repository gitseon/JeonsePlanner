# 검증 결과

## 4.2 요청 분석 실행 결과

2026-11-19, 실제 GMS 키로 빠른 모델(`fast_model`)에 `analyze()`를 호출한 출력(키·요청 헤더는 출력하지 않음).

입력 1: `마포구에서 전세 3억 이하, 자기자금 8천, 월 이자 100만 원 이하` (이전 조건 없음)

```
intent='plan' reason='마포구에서 전세자금 대출 계획을 요청했습니다.'
conditions: gu='마포구', area_min_m2=None, apt_nm=None, repay_type=None,
            deposit_max_won=300000000, own_funds_won=80000000, monthly_cap_won=1000000
question=None
```

입력 2(후속): `서대문구로 바꿔줘` (이전 조건 = 위 조건)

```
intent='plan' reason='기존 지역 조건을 마포구에서 서대문구로 변경합니다.'
conditions: gu='서대문구', 나머지 모두 None   # 이번 메시지에서 말한 값만
question=None
```

`merge_conditions` 결과: `gu='서대문구', deposit_max_won=300000000, own_funds_won=80000000, monthly_cap_won=1000000`, 나머지 None.

판정: 기대값과 일치. 호출은 위 2회(+ 콘솔 인코딩 때문에 한글이 깨져 같은 스크립트를 UTF-8 출력으로 1회 다시 실행, 결과 동일).
