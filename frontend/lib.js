/* 순수 도우미 함수. DOM·네트워크에 닿지 않으므로 node --test 로 그대로 검증한다.
 * 브라우저에서는 window.Lib, Node 에서는 module.exports 로 노출한다. */
(function (root) {
  "use strict";

  // 금융감독원 오픈 API 이용약관 제9조 제4항: 제공받은 정보로 만든 화면에는 이 출처를 명시해야 한다.
  const FSS_ATTRIBUTION = "이 결과는 금융상품통합비교공시시스템(금융감독원) 금융회사 상품정보를 사용한 결과입니다.";
  const DISCLAIMER = "이 결과는 공개된 실거래·금융상품 공시 정보로 계산한 참고 자료입니다. 실제 대출 가능 여부와 금리·한도는 " +
    "금융회사 심사에 따라 달라지며, 금융 전문가의 상담을 대신하지 않습니다.";

  const GENERIC_ERROR = "요청을 처리하지 못했습니다. 잠시 후 다시 시도해 주세요.";
  const STATUS_FAIL = "서버 상태를 확인하지 못했습니다. 백엔드가 실행 중인지 확인해 주세요.";

  // 오류 코드 → 사용자에게 보여 줄 문구. 서버가 보낸 message 는 쓰지 않는다(키·URL·스택이 섞일 수 있다).
  const ERROR_TEXT = {
    NETWORK: "서버에 연결할 수 없습니다. 백엔드가 실행 중인지 확인해 주세요.",
    TIMEOUT: "응답이 너무 오래 걸립니다. 잠시 후 다시 시도해 주세요.",
    INTERNAL: GENERIC_ERROR,
    LLM_KEY_MISSING: "LLM API 키(GMS_KEY)가 설정되지 않아 대화를 할 수 없습니다. backend/.env 파일에 GMS_KEY를 넣고 " +
      "백엔드를 다시 시작해 주세요. (README 3절 참고)",
    NOT_FOUND: "찾는 항목이 없습니다. 이미 삭제되었을 수 있어요.",
    SERVER: "서버에 문제가 생겼습니다. 잠시 후 다시 시도해 주세요.",
    BAD_RESPONSE: "서버 응답을 해석하지 못했습니다.",
    METHOD_NOT_ALLOWED: "지원하지 않는 요청입니다.",
    VALIDATION: "입력값을 확인해 주세요.",
    HTTP_ERROR: GENERIC_ERROR,
  };

  const FIELD_LABEL = {
    title: "제목", schedule_date: "날짜", start_time: "시작 시각", end_time: "종료 시각", memo: "메모",
    gu: "구", apt_nm: "아파트", deal_id: "매물 ID", deposit_won: "보증금", product_id: "상품 ID",
    product_name: "상품명", loan_won: "대출액", monthly_interest_won: "월 이자", message: "메시지", session_id: "세션",
  };

  const STEP_LABEL = {
    analyze: "분석", plan: "계획 수립", execute: "실행", judge: "판정", rag: "규정 검색", respond: "답변 작성",
  };
  const TOOL_LABEL = {
    search_jeonse_deals: "전세 실거래 조회",
    get_jeonse_loan_products: "전세자금대출 상품 조회",
    get_base_rate: "기준금리 조회",
    search_regulations: "규정 근거 검색",
  };

  // ---------- 금액·표시 ----------

  function isNum(v) {
    return typeof v === "number" && Number.isFinite(v);
  }

  /** 300000000 → "3억 원", 120000000 → "1억 2,000만 원", 12345 → "12,345원". 값이 없으면 "-". (10만 원 미만만 원 단위 그대로 — 그 위는 백엔드 format_won 과 같은 규칙) */
  function formatWon(won) {
    if (!isNum(won)) return "-";
    const n = Math.trunc(won);
    if (n < 0) return "-" + formatWon(-n);
    const eok = Math.floor(n / 100000000);
    const man = Math.floor((n % 100000000) / 10000);
    if (n < 100000) return n.toLocaleString("en-US") + "원";   // 10만 원 미만은 원 단위 그대로(백엔드는 1만 원 미만만)
    const parts = [];
    if (eok) parts.push(eok.toLocaleString("en-US") + "억");
    if (man) parts.push(man.toLocaleString("en-US") + "만");
    return parts.join(" ") + " 원";
  }

  function formatRange(min, max) {
    const hasMin = isNum(min);
    const hasMax = isNum(max);
    if (!hasMin && !hasMax) return "-";
    if (!hasMin) return formatWon(max);
    if (!hasMax || min === max) return formatWon(min);
    return formatWon(min) + " ~ " + formatWon(max);
  }

  function formatRate(min, max) {
    const hasMin = isNum(min);
    const hasMax = isNum(max);
    if (!hasMin && !hasMax) return "-";
    if (!hasMin) return max + "%";
    if (!hasMax || min === max) return min + "%";
    return min + "% ~ " + max + "%";
  }

  function toolLabel(name) {
    if (typeof name !== "string" || !name) return "Tool";
    return TOOL_LABEL[name] || name;
  }

  // ---------- 실행 과정 타임라인 ----------

  function stepName(step) {
    return typeof step === "string" && step ? (STEP_LABEL[step] || step) : "";
  }

  function rowFor(s) {
    const base = {
      seq: s.seq, kind: "other", label: String(s.type), round: Number.isInteger(s.round) ? s.round : 0,
      step: s.step || null, tool: s.tool || null, ok: null, failed: false, errorCode: null, elapsedMs: null,
    };
    const where = stepName(s.step);
    switch (s.type) {
      case "step_start":
        return { ...base, kind: "step", label: (where || "단계") + " 시작" };
      case "step_end":
        return { ...base, kind: "step", label: (where || "단계") + " 완료" };
      case "decision":
        return { ...base, kind: "decision", label: "판단 기록" + (where ? " (" + where + ")" : "") };
      case "tool_call":
        return { ...base, kind: "tool_call", label: toolLabel(s.tool) + " 호출" };
      case "tool_result": {
        const ok = typeof s.ok === "boolean" ? s.ok : null;
        return {
          ...base, kind: "tool_result", label: toolLabel(s.tool), ok, failed: ok === false,
          errorCode: s.error_code || null, elapsedMs: isNum(s.elapsed_ms) ? s.elapsed_ms : null,
        };
      }
      case "error":
        return { ...base, kind: "error", failed: true, label: "오류 발생" + (where ? " (" + where + ")" : "") };
      default:
        return base;
    }
  }

  /** StepView[] → 화면용 행. seq 순으로 정렬하고, round 가 오르는 지점(replan)에 "재계획 N회차" 구분선을 넣는다. */
  function buildTimeline(steps) {
    if (!Array.isArray(steps)) return [];
    const sorted = steps.filter((s) => s && typeof s === "object").slice().sort((a, b) => a.seq - b.seq);
    const rows = [];
    let seen = 0;
    for (const s of sorted) {
      const row = rowFor(s);
      if (s.type === "replan") {
        rows.push({ ...row, kind: "separator", label: "재계획 " + row.round + "회차" });
        seen = Math.max(seen, row.round);
        continue;
      }
      if (row.round > seen) {
        rows.push({ seq: s.seq, kind: "separator", label: "재계획 " + row.round + "회차", round: row.round, step: null,
          tool: null, ok: null, failed: false, errorCode: null, elapsedMs: null });
        seen = row.round;
      }
      rows.push(row);
    }
    return rows;
  }

  // ---------- 오류 문구 ----------

  function detailArray(x) {
    if (Array.isArray(x)) return x;
    if (x && typeof x === "object" && Array.isArray(x.detail)) return x.detail;
    return null;
  }

  function describeDetail(detail) {
    const labels = [];
    let orderIssue = false;
    for (const e of detail) {
      const loc = e && Array.isArray(e.loc) ? e.loc : [];
      const last = loc.length ? loc[loc.length - 1] : null;
      if (loc.length <= 1 && e && e.type === "value_error") {
        orderIssue = true;
        continue;
      }
      const label = FIELD_LABEL[last] || "입력값";
      if (!labels.includes(label)) labels.push(label);
    }
    const parts = [];
    if (labels.length) parts.push("입력값을 확인해 주세요: " + labels.join(", "));
    if (orderIssue) parts.push("시작 시각은 종료 시각보다 빨라야 합니다.");
    return parts.length ? parts.join(" ") : ERROR_TEXT.VALIDATION;
  }

  /** {code,message}(백엔드·apiFetch 오류) 또는 422 detail → 사용자용 한국어 문구. 서버 원문은 절대 그대로 쓰지 않는다. */
  function describeError(errorOrDetail) {
    const detail = detailArray(errorOrDetail);
    if (detail) return describeDetail(detail);
    if (errorOrDetail && typeof errorOrDetail === "object" && typeof errorOrDetail.code === "string") {
      return Object.prototype.hasOwnProperty.call(ERROR_TEXT, errorOrDetail.code) ? ERROR_TEXT[errorOrDetail.code] : GENERIC_ERROR;
    }
    return GENERIC_ERROR;
  }

  /** HTTP 실패 응답 → {code, message, status}. body 는 422 의 detail 배열 외에는 읽지 않는다. */
  function errorFromHttp(status, body) {
    let code = "HTTP_ERROR";
    if (status === 404) code = "NOT_FOUND";
    else if (status === 405) code = "METHOD_NOT_ALLOWED";
    else if (status === 422) code = "VALIDATION";
    else if (status >= 500) code = "SERVER";
    const message = code === "VALIDATION" && detailArray(body) ? describeDetail(detailArray(body)) : describeError({ code });
    return { code, message, status };
  }

  // ---------- 설정 상태 ----------

  /** /api/health 응답 → 배너 문구 목록. 환경변수 이름만 적고 값은 다루지 않는다. null 이면 상태 확인 실패 배너 하나. */
  function healthBanners(health) {
    if (!health || typeof health !== "object") return [STATUS_FAIL];
    const out = [];
    if (health.llm_key === false) {
      out.push("GMS_KEY가 없어 대화를 할 수 없습니다 — backend/.env 에 GMS_KEY를 설정하고 백엔드를 다시 시작하세요 (README 3절 참고).");
    }
    if (health.data_go_kr_key === false) {
      out.push("DATA_GO_KR_KEY(공공데이터포털 키)가 없어 전세 실거래가를 조회할 수 없습니다 — backend/.env 를 확인하세요.");
    }
    if (health.fss_key === false) {
      out.push("FSS_FINLIFE_KEY(금융감독원 키)가 없어 전세자금대출 상품을 조회할 수 없습니다 — backend/.env 를 확인하세요.");
    }
    if (health.ecos_key === false) {
      out.push("ECOS_KEY(한국은행 키)가 없어 기준금리 보조 정보를 조회할 수 없습니다. 추천은 기준금리 없이도 동작합니다.");
    }
    return out;
  }

  // ---------- 계획 폼 ----------

  const TIME_RE = /^([01]\d|2[0-3]):[0-5]\d$/;

  function validDate(s) {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s);
    if (!m) return false;
    const y = Number(m[1]);
    const mo = Number(m[2]);
    const d = Number(m[3]);
    const dt = new Date(Date.UTC(y, mo - 1, d));
    return dt.getUTCFullYear() === y && dt.getUTCMonth() === mo - 1 && dt.getUTCDate() === d;
  }

  function str(v) {
    return typeof v === "string" ? v.trim() : v === null || v === undefined ? "" : String(v).trim();
  }

  /** 제목·날짜 필수, 시각은 0 으로 채운 HH:MM, 시작 < 종료. 반환 {ok, errors:{필드:문구}}. */
  function validatePlanForm(values) {
    const v = values || {};
    const errors = {};
    const title = str(v.title);
    if (!title) errors.title = "제목을 입력해 주세요.";
    else if (title.length > 100) errors.title = "제목은 100자 이내로 입력해 주세요.";
    const date = str(v.schedule_date);
    if (!date) errors.schedule_date = "날짜를 선택해 주세요.";
    else if (!validDate(date)) errors.schedule_date = "날짜는 YYYY-MM-DD 형식으로 입력해 주세요.";
    const start = str(v.start_time);
    const end = str(v.end_time);
    if (start && !TIME_RE.test(start)) errors.start_time = "시작 시각은 09:00처럼 두 자리 시:분으로 입력해 주세요.";
    if (end && !TIME_RE.test(end)) errors.end_time = "종료 시각은 09:00처럼 두 자리 시:분으로 입력해 주세요.";
    if (start && end && !errors.start_time && !errors.end_time && start >= end) {
      errors.end_time = "시작 시각은 종료 시각보다 빨라야 합니다.";
    }
    if (str(v.memo).length > 500) errors.memo = "메모는 500자 이내로 입력해 주세요.";
    return { ok: Object.keys(errors).length === 0, errors };
  }

  const TEXT_FIELDS = ["gu", "apt_nm", "deal_id", "product_id", "product_name", "start_time", "end_time", "memo"];
  const MONEY_FIELDS = ["deposit_won", "loan_won", "monthly_interest_won"];

  function moneyOrNull(v) {
    if (typeof v === "number") return Number.isInteger(v) && v >= 0 ? v : null;
    if (typeof v === "string" && /^\d+$/.test(v.trim())) return Number(v.trim());
    return null;
  }

  /** 폼 값(또는 PlanOut) → PlanIn 요청 본문. 빈 문자열은 null, 금액은 0 이상 정수만. id·생성일 같은 나머지 키는 버린다. */
  function planToPayload(values) {
    const v = values || {};
    const out = { title: str(v.title), schedule_date: str(v.schedule_date) };
    for (const k of TEXT_FIELDS) out[k] = str(v[k]) || null;
    for (const k of MONEY_FIELDS) out[k] = moneyOrNull(v[k]);
    return out;
  }

  function titleFromRecommendation(rec) {
    const apt = rec && typeof rec.apt_nm === "string" ? rec.apt_nm.trim() : "";
    return (apt ? apt + " 전세 상담" : "전세 상담").slice(0, 100);
  }

  /** 상담 계획에는 매물과 계산값을 옮긴다. 공시 상품 식별자와 이름은 추천 화면에서만 사용한다. */
  function recommendationToPlanFields(rec, conditions) {
    const r = rec || {};
    const gu = conditions && typeof conditions.gu === "string" && conditions.gu ? conditions.gu : null;
    const text = (x) => (x === null || x === undefined || x === "" ? null : String(x));
    return {
      title: titleFromRecommendation(r), gu, apt_nm: text(r.apt_nm), deal_id: text(r.deal_id),
      deposit_won: isNum(r.deposit_won) ? r.deposit_won : null, loan_won: isNum(r.loan_won) ? r.loan_won : null,
      monthly_interest_won: isNum(r.monthly_interest_max_won) ? r.monthly_interest_max_won : null,
    };
  }

  function formatPlanTime(plan) {
    const s = plan && plan.start_time;
    const e = plan && plan.end_time;
    if (s && e) return s + " ~ " + e;
    if (s) return s + " ~";
    if (e) return "~ " + e;
    return "-";
  }

  function overlapLines(overlaps) {
    if (!Array.isArray(overlaps)) return [];
    return overlaps.map((p) => {
      const t = formatPlanTime(p);
      return p.title + " — " + p.schedule_date + (t === "-" ? "" : " " + t);
    });
  }

  function shortId(id) {
    return typeof id === "string" && id ? id.slice(0, 8) : "-";
  }

  /** "2026-11-19T10:00:00" → "2026-11-19 10:00" */
  function formatCreated(ts) {
    if (typeof ts !== "string" || !ts) return "-";
    const m = /^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})/.exec(ts);
    return m ? m[1] + " " + m[2] : ts;
  }

  // ---------- 답변 카드 보조 ----------

  /** criteria → [[라벨, 값], ...]. 값이 없는 항목은 건너뛴다. */
  function criteriaLines(criteria) {
    const c = criteria && typeof criteria === "object" ? criteria : {};
    const lines = [];
    if (c.rate_basis) lines.push(["금리 기준", String(c.rate_basis)]);
    if (c.own_funds_assumed_zero === true) lines.push(["자기자금", "0원 (알려 주지 않아 0원으로 가정)"]);
    else if (isNum(c.own_funds_won)) lines.push(["자기자금", formatWon(c.own_funds_won)]);
    if (isNum(c.monthly_cap_won)) lines.push(["월 이자 상한", formatWon(c.monthly_cap_won)]);
    if (isNum(c.max_loan_at_best_rate_won)) lines.push(["최고 금리 기준 최대 대출액", formatWon(c.max_loan_at_best_rate_won)]);
    if (isNum(c.max_deposit_won)) lines.push(["역산한 최대 보증금", formatWon(c.max_deposit_won)]);
    return lines;
  }

  function baseRateLine(baseRate) {
    if (!baseRate || !isNum(baseRate.rate)) return null;
    const head = "한국은행 기준금리 " + baseRate.rate.toFixed(2) + "% (" + baseRate.month + " 기준)";
    return baseRate.changed_recently ? head + " — 최근 3개월 사이 변동이 있었습니다." : head;
  }

  // ---------- 저장소(차단돼도 동작해야 한다) ----------

  function safeStorageGet(getStorage, key) {
    try {
      const v = getStorage().getItem(key);
      return v === undefined ? null : v;
    } catch (e) {
      return null;
    }
  }

  function safeStorageSet(getStorage, key, value) {
    try {
      getStorage().setItem(key, value);
      return true;
    } catch (e) {
      return false;
    }
  }

  const api = {
    DISCLAIMER, FSS_ATTRIBUTION, formatWon, formatRange, formatRate, toolLabel, buildTimeline, describeError, errorFromHttp,
    healthBanners, validatePlanForm, planToPayload, titleFromRecommendation, recommendationToPlanFields,
    formatPlanTime, overlapLines, shortId, formatCreated, criteriaLines, baseRateLine, safeStorageGet, safeStorageSet,
  };
  if (typeof window !== "undefined") root.Lib = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : globalThis);
