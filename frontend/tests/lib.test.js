"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const L = require("../lib.js");

test("formatWon: 억·만·원 단위", () => {
  assert.equal(L.formatWon(300000000), "3억 원");
  assert.equal(L.formatWon(120000000), "1억 2,000만 원");
  assert.equal(L.formatWon(0), "0원");
  assert.equal(L.formatWon(12345), "12,345원");
  assert.equal(L.formatWon(15000000), "1,500만 원");
  assert.equal(L.formatWon(1250000000), "12억 5,000만 원");
  assert.equal(L.formatWon(12345678), "1,234만 원");
  assert.equal(L.formatWon(50000), "50,000원");
  assert.equal(L.formatWon(100000), "10만 원");
  assert.equal(L.formatWon(-12345), "-12,345원");
});

test("formatWon: 값이 없거나 숫자가 아니면 -", () => {
  assert.equal(L.formatWon(null), "-");
  assert.equal(L.formatWon(undefined), "-");
  assert.equal(L.formatWon("abc"), "-");
  assert.equal(L.formatWon(NaN), "-");
  assert.equal(L.formatWon(Infinity), "-");
});

test("formatRange", () => {
  assert.equal(L.formatRange(500000, 800000), "50만 원 ~ 80만 원");
  assert.equal(L.formatRange(800000, 800000), "80만 원");
  assert.equal(L.formatRange(null, 800000), "80만 원");
  assert.equal(L.formatRange(500000, null), "50만 원");
  assert.equal(L.formatRange(null, null), "-");
});

test("formatRate", () => {
  assert.equal(L.formatRate(3.5, 4.25), "3.5% ~ 4.25%");
  assert.equal(L.formatRate(null, 4.25), "4.25%");
  assert.equal(L.formatRate(null, null), "-");
});

const STEPS = [
  { seq: 1, type: "step_start", step: "analyze", round: 0 },
  { seq: 2, type: "decision", step: "analyze", round: 0 },
  { seq: 3, type: "step_end", step: "analyze", round: 0 },
  { seq: 4, type: "tool_call", step: "execute", tool: "search_jeonse_deals", round: 0 },
  { seq: 5, type: "tool_result", step: "execute", tool: "search_jeonse_deals", ok: true, elapsed_ms: 120, round: 0 },
  { seq: 6, type: "tool_result", step: "execute", tool: "get_base_rate", ok: false, error_code: "INVALID_KEY", elapsed_ms: 5, round: 0 },
  { seq: 7, type: "replan", step: "judge", round: 1 },
  { seq: 8, type: "step_start", step: "plan", round: 1 },
  { seq: 9, type: "tool_result", step: "execute", tool: "get_jeonse_loan_products", ok: true, elapsed_ms: 40.5, round: 1 },
];

test("buildTimeline: 순서·한글 라벨·재계획 구분선", () => {
  const rows = L.buildTimeline(STEPS.slice().reverse());   // 순서가 뒤집혀 와도 seq 순
  assert.deepEqual(rows.map((r) => r.seq), [1, 2, 3, 4, 5, 6, 7, 8, 9]);
  assert.deepEqual(rows.map((r) => r.kind), [
    "step", "decision", "step", "tool_call", "tool_result", "tool_result", "separator", "step", "tool_result"]);
  assert.equal(rows[0].label, "분석 시작");
  assert.equal(rows[2].label, "분석 완료");
  assert.equal(rows[3].label, "전세 실거래 조회 호출");
  assert.equal(rows[6].label, "재계획 1회차");
  assert.equal(rows[6].round, 1);
  assert.equal(rows[7].label, "계획 수립 시작");
});

test("buildTimeline: Tool 결과의 성공·실패 표시", () => {
  const rows = L.buildTimeline(STEPS);
  const ok = rows[4];
  assert.equal(ok.label, "전세 실거래 조회");
  assert.equal(ok.ok, true);
  assert.equal(ok.failed, false);
  assert.equal(ok.elapsedMs, 120);
  assert.equal(ok.errorCode, null);
  const bad = rows[5];
  assert.equal(bad.label, "기준금리 조회");
  assert.equal(bad.ok, false);
  assert.equal(bad.failed, true);
  assert.equal(bad.errorCode, "INVALID_KEY");
  assert.equal(rows[8].elapsedMs, 40.5);
});

test("buildTimeline: replan 이벤트 없이 round만 올라가도 구분선을 넣고, 같은 round에는 다시 넣지 않는다", () => {
  const rows = L.buildTimeline([
    { seq: 1, type: "step_start", step: "plan", round: 0 },
    { seq: 2, type: "step_start", step: "plan", round: 2 },
    { seq: 3, type: "step_end", step: "plan", round: 2 },
  ]);
  assert.deepEqual(rows.map((r) => r.kind), ["step", "separator", "step", "step"]);
  assert.equal(rows[1].label, "재계획 2회차");
});

test("buildTimeline: 오류·알 수 없는 type·빈 입력", () => {
  const rows = L.buildTimeline([
    { seq: 1, type: "error", step: "execute", round: 0 },
    { seq: 2, type: "mystery", round: 0 },
  ]);
  assert.equal(rows[0].kind, "error");
  assert.equal(rows[0].failed, true);
  assert.equal(rows[0].label, "오류 발생 (실행)");
  assert.equal(rows[1].kind, "other");
  assert.equal(rows[1].label, "mystery");
  assert.deepEqual(L.buildTimeline(null), []);
  assert.deepEqual(L.buildTimeline([]), []);
});

test("describeError: {code, message}", () => {
  assert.equal(L.describeError({ code: "NETWORK", message: "x" }),
    "서버에 연결할 수 없습니다. 백엔드가 실행 중인지 확인해 주세요.");
  assert.equal(L.describeError({ code: "TIMEOUT", message: "x" }),
    "응답이 너무 오래 걸립니다. 잠시 후 다시 시도해 주세요.");
  assert.equal(L.describeError({ code: "INTERNAL", message: "x" }),
    "요청을 처리하지 못했습니다. 잠시 후 다시 시도해 주세요.");
  const key = L.describeError({ code: "LLM_KEY_MISSING", message: "x" });
  assert.match(key, /GMS_KEY/);
  assert.match(key, /backend\/\.env/);
});

test("describeError: 알 수 없는 코드의 서버 원문(스택·URL·키)은 그대로 보이지 않는다", () => {
  const raw = "Traceback (most recent call last): http://localhost:8000/x?serviceKey=SECRET123";
  const out = L.describeError({ code: "WEIRD", message: raw });
  assert.equal(out, "요청을 처리하지 못했습니다. 잠시 후 다시 시도해 주세요.");
  for (const bad of ["Traceback", "http", "SECRET123"]) assert.ok(!out.includes(bad));
  assert.equal(L.describeError("Traceback http://x"), "요청을 처리하지 못했습니다. 잠시 후 다시 시도해 주세요.");
  assert.equal(L.describeError(null), "요청을 처리하지 못했습니다. 잠시 후 다시 시도해 주세요.");
});

test("describeError: FastAPI 422 detail 배열 — loc의 필드 이름만 쓴다", () => {
  const detail = [{ loc: ["body", "title"], msg: "String should have at least 1 character", type: "string_too_short" }];
  assert.equal(L.describeError(detail), "입력값을 확인해 주세요: 제목");
  assert.equal(L.describeError({ detail }), "입력값을 확인해 주세요: 제목");
  const two = [
    { loc: ["body", "schedule_date"], msg: "Input should be a valid date", type: "date_parsing" },
    { loc: ["body", "start_time"], msg: "String should match pattern", type: "string_pattern_mismatch" },
    { loc: ["body", "schedule_date"], msg: "again", type: "x" },
  ];
  assert.equal(L.describeError(two), "입력값을 확인해 주세요: 날짜, 시작 시각");
  assert.equal(L.describeError([{ loc: ["body", "zzz"], msg: "m", type: "t" }]), "입력값을 확인해 주세요: 입력값");
});

test("describeError: 시작·종료 순서 위반(모델 검증)", () => {
  const detail = [{ loc: ["body"], msg: "Value error, 시작 시각은 종료 시각보다 빨라야 합니다", type: "value_error" }];
  assert.equal(L.describeError(detail), "시작 시각은 종료 시각보다 빨라야 합니다.");
});

test("errorFromHttp: 상태 코드별 친절한 문구와 코드", () => {
  const nf = L.errorFromHttp(404, { detail: "그런 계획이 없습니다." });
  assert.equal(nf.code, "NOT_FOUND");
  assert.equal(nf.status, 404);
  assert.equal(nf.message, "찾는 항목이 없습니다. 이미 삭제되었을 수 있어요.");
  const v = L.errorFromHttp(422, { detail: [{ loc: ["body", "memo"], msg: "m", type: "t" }] });
  assert.equal(v.code, "VALIDATION");
  assert.equal(v.message, "입력값을 확인해 주세요: 메모");
  const s = L.errorFromHttp(500, { detail: "서버 오류가 발생했습니다." });
  assert.equal(s.code, "SERVER");
  assert.equal(s.message, "서버에 문제가 생겼습니다. 잠시 후 다시 시도해 주세요.");
  const other = L.errorFromHttp(418, null);
  assert.equal(other.code, "HTTP_ERROR");
  assert.equal(other.message, "요청을 처리하지 못했습니다. 잠시 후 다시 시도해 주세요.");
  assert.equal(L.errorFromHttp(405, {}).message, "지원하지 않는 요청입니다.");
});

test("healthBanners: 누락된 키마다 환경변수 이름이 든 안내", () => {
  const all = L.healthBanners({ llm_key: true, data_go_kr_key: true, fss_key: true, ecos_key: true, rag_index: false });
  assert.deepEqual(all, []);
  const b = L.healthBanners({ llm_key: false, data_go_kr_key: false, fss_key: false, ecos_key: false, rag_index: true });
  assert.equal(b.length, 4);
  assert.match(b[0], /GMS_KEY/);
  assert.match(b[0], /backend\/\.env/);
  assert.match(b[1], /DATA_GO_KR_KEY/);
  assert.match(b[2], /FSS_FINLIFE_KEY/);
  assert.match(b[3], /ECOS_KEY/);
  assert.equal(L.healthBanners({ llm_key: true, data_go_kr_key: true, fss_key: true, ecos_key: false }).length, 1);
});

test("healthBanners: 상태를 못 읽으면 확인 실패 배너", () => {
  assert.deepEqual(L.healthBanners(null), ["서버 상태를 확인하지 못했습니다. 백엔드가 실행 중인지 확인해 주세요."]);
  assert.deepEqual(L.healthBanners("x"), ["서버 상태를 확인하지 못했습니다. 백엔드가 실행 중인지 확인해 주세요."]);
});

const OK_FORM = { title: "마포 상담", schedule_date: "2026-11-20", start_time: "09:00", end_time: "10:00", memo: "" };

test("validatePlanForm: 정상", () => {
  assert.deepEqual(L.validatePlanForm(OK_FORM), { ok: true, errors: {} });
  assert.equal(L.validatePlanForm({ title: "a", schedule_date: "2026-11-20" }).ok, true);
});

test("validatePlanForm: 제목·날짜 필수", () => {
  const r = L.validatePlanForm({ title: "   ", schedule_date: "" });
  assert.equal(r.ok, false);
  assert.equal(r.errors.title, "제목을 입력해 주세요.");
  assert.equal(r.errors.schedule_date, "날짜를 선택해 주세요.");
  assert.equal(L.validatePlanForm({ ...OK_FORM, title: "가".repeat(101) }).errors.title, "제목은 100자 이내로 입력해 주세요.");
  assert.equal(L.validatePlanForm({ ...OK_FORM, title: "가".repeat(100) }).ok, true);
});

test("validatePlanForm: 날짜 형식과 실제 달력", () => {
  const msg = "날짜는 YYYY-MM-DD 형식으로 입력해 주세요.";
  assert.equal(L.validatePlanForm({ ...OK_FORM, schedule_date: "2026/11/20" }).errors.schedule_date, msg);
  assert.equal(L.validatePlanForm({ ...OK_FORM, schedule_date: "2026-02-30" }).errors.schedule_date, msg);
  assert.equal(L.validatePlanForm({ ...OK_FORM, schedule_date: "2028-02-29" }).ok, true);
});

test("validatePlanForm: 시각은 0으로 채운 HH:MM", () => {
  const r = L.validatePlanForm({ ...OK_FORM, start_time: "9:00", end_time: "24:00" });
  assert.equal(r.errors.start_time, "시작 시각은 09:00처럼 두 자리 시:분으로 입력해 주세요.");
  assert.equal(r.errors.end_time, "종료 시각은 09:00처럼 두 자리 시:분으로 입력해 주세요.");
  assert.equal(L.validatePlanForm({ ...OK_FORM, start_time: "", end_time: "" }).ok, true);
  assert.equal(L.validatePlanForm({ ...OK_FORM, start_time: "09:00", end_time: "" }).ok, true);
});

test("validatePlanForm: 시작은 종료보다 빨라야 한다", () => {
  const msg = "시작 시각은 종료 시각보다 빨라야 합니다.";
  assert.equal(L.validatePlanForm({ ...OK_FORM, start_time: "10:00", end_time: "10:00" }).errors.end_time, msg);
  assert.equal(L.validatePlanForm({ ...OK_FORM, start_time: "11:00", end_time: "10:00" }).errors.end_time, msg);
  assert.equal(L.validatePlanForm({ ...OK_FORM, start_time: "09:59", end_time: "10:00" }).ok, true);
});

test("validatePlanForm: 메모 500자", () => {
  assert.equal(L.validatePlanForm({ ...OK_FORM, memo: "x".repeat(501) }).errors.memo, "메모는 500자 이내로 입력해 주세요.");
  assert.equal(L.validatePlanForm({ ...OK_FORM, memo: "x".repeat(500) }).ok, true);
});

test("planToPayload: 공백 제거, 빈 값은 null, 숫자는 정수만", () => {
  const p = L.planToPayload({
    title: "  제목 ", schedule_date: "2026-11-20", start_time: "", end_time: "10:00", memo: "  ",
    gu: "마포구", apt_nm: "래미안", deal_id: 12, deposit_won: 300000000, product_id: null, product_name: "",
    loan_won: "abc", monthly_interest_won: 1.5, id: "p1", created_at: "x",
  });
  assert.deepEqual(p, {
    title: "제목", gu: "마포구", apt_nm: "래미안", deal_id: "12", deposit_won: 300000000,
    product_id: null, product_name: null, loan_won: null, monthly_interest_won: null,
    schedule_date: "2026-11-20", start_time: null, end_time: "10:00", memo: null,
  });
});

test("titleFromRecommendation", () => {
  assert.equal(L.titleFromRecommendation({ apt_nm: "래미안 퍼스티지", product_name: "x" }), "래미안 퍼스티지 전세 상담");
  assert.equal(L.titleFromRecommendation({}), "전세 상담");
  assert.equal(L.titleFromRecommendation(null), "전세 상담");
  assert.equal(L.titleFromRecommendation({ apt_nm: "가".repeat(200) }).length, 100);
});

test("recommendationToPlanFields: 상담 일정에 금융상품 식별자와 이름을 복사하지 않는다", () => {
  const f = L.recommendationToPlanFields({
    apt_nm: "래미안", deal_id: "D1", deposit_won: 300000000, product_id: "P1", product_name: "전세대출",
    loan_won: 200000000, monthly_interest_min_won: 500000, monthly_interest_max_won: 700000,
  }, { gu: "마포구" });
  assert.deepEqual(f, {
    title: "래미안 전세 상담", gu: "마포구", apt_nm: "래미안", deal_id: "D1", deposit_won: 300000000,
    loan_won: 200000000, monthly_interest_won: 700000,
  });
  const payload = L.planToPayload({ ...f, schedule_date: "2026-11-20" });
  assert.equal(payload.product_id, null);
  assert.equal(payload.product_name, null);
  assert.equal(L.recommendationToPlanFields({ apt_nm: "a" }, null).gu, null);
});

test("formatPlanTime / overlapLines", () => {
  assert.equal(L.formatPlanTime({ start_time: "09:00", end_time: "10:00" }), "09:00 ~ 10:00");
  assert.equal(L.formatPlanTime({ start_time: "09:00", end_time: null }), "09:00 ~");
  assert.equal(L.formatPlanTime({ start_time: null, end_time: "10:00" }), "~ 10:00");
  assert.equal(L.formatPlanTime({}), "-");
  assert.deepEqual(L.overlapLines([{ title: "A 상담", schedule_date: "2026-11-20", start_time: "09:30", end_time: "10:30" }]),
    ["A 상담 — 2026-11-20 09:30 ~ 10:30"]);
  assert.deepEqual(L.overlapLines(null), []);
});

test("criteriaLines: 판단 기준 문장", () => {
  const lines = L.criteriaLines({
    rate_basis: "공시 최고 금리", own_funds_won: 80000000, monthly_cap_won: 1000000,
    max_loan_at_best_rate_won: 250000000, max_deposit_won: 330000000, own_funds_assumed_zero: false,
  });
  assert.deepEqual(lines, [
    ["금리 기준", "공시 최고 금리"],
    ["자기자금", "8,000만 원"],
    ["월 이자 상한", "100만 원"],
    ["최고 금리 기준 최대 대출액", "2억 5,000만 원"],
    ["역산한 최대 보증금", "3억 3,000만 원"],
  ]);
  const assumed = L.criteriaLines({ rate_basis: "공시 최고 금리", own_funds_won: null, own_funds_assumed_zero: true });
  assert.deepEqual(assumed, [["금리 기준", "공시 최고 금리"], ["자기자금", "0원 (알려 주지 않아 0원으로 가정)"]]);
  assert.deepEqual(L.criteriaLines({}), []);
  assert.deepEqual(L.criteriaLines(null), []);
});

test("baseRateLine", () => {
  assert.equal(L.baseRateLine({ month: "202611", rate: 2.5, changed_recently: true }),
    "한국은행 기준금리 2.50% (202611 기준) — 최근 3개월 사이 변동이 있었습니다.");
  assert.equal(L.baseRateLine({ month: "202611", rate: 2.5, changed_recently: false }),
    "한국은행 기준금리 2.50% (202611 기준)");
  assert.equal(L.baseRateLine(null), null);
});

test("toolLabel / safeStorage", () => {
  assert.equal(L.toolLabel("get_base_rate"), "기준금리 조회");
  assert.equal(L.toolLabel("unknown_tool"), "unknown_tool");
  assert.equal(L.toolLabel(null), "Tool");
  const mem = {};
  const store = { getItem: (k) => (k in mem ? mem[k] : null), setItem: (k, v) => { mem[k] = v; } };
  assert.equal(L.safeStorageSet(() => store, "k", "v"), true);
  assert.equal(L.safeStorageGet(() => store, "k"), "v");
  const boom = () => { throw new Error("blocked"); };
  assert.equal(L.safeStorageGet(boom, "k"), null);
  assert.equal(L.safeStorageSet(boom, "k", "v"), false);
  assert.equal(L.safeStorageSet(() => ({ setItem: boom }), "k", "v"), false);
});

test("DISCLAIMER 고정 문구", () => {
  assert.match(L.DISCLAIMER, /참고 자료/);
  assert.match(L.DISCLAIMER, /금융 전문가의 상담을 대신하지 않습니다/);
});

test("shortId / formatCreated", () => {
  assert.equal(L.shortId("0123456789abcdef0123456789abcdef"), "01234567");
  assert.equal(L.shortId(null), "-");
  assert.equal(L.formatCreated("2026-11-19T10:05:33"), "2026-11-19 10:05");
  assert.equal(L.formatCreated(""), "-");
  assert.equal(L.formatCreated("이상한 값"), "이상한 값");
});

test("FSS_ATTRIBUTION: 금감원 약관 제9조 제4항이 요구하는 출처 문구를 담는다", () => {
  assert.ok(L.FSS_ATTRIBUTION.includes("금융상품통합비교공시시스템(금융감독원) 금융회사 상품정보"));
  assert.match(L.FSS_ATTRIBUTION, /사용한 결과/);
});
