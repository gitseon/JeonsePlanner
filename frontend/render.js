/* 대화 화면의 렌더링: 답변 카드, 실행 과정 타임라인, 겹침 경고. 모든 값은 textContent 로만 들어간다. */
(function (root) {
  "use strict";
  const { el, clear, badge, tableWrap } = root.Dom;
  const Lib = root.Lib;

  function section(title, ...children) {
    return el("section", { cls: "block" }, el("h3", { text: title }), children);
  }

  function list(items) {
    return el("ul", {}, items.map((t) => el("li", { text: t })));
  }

  function sourceRow(source) {
    const details = [source.title, source.articles, source.source_type].filter(Boolean).join(" · ");
    const text = "[근거 " + source.number + "] " + (details || "제목 없음");
    let url;
    try {
      url = new URL(source.url);
    } catch {
      return el("li", { text });
    }
    if (url.protocol !== "https:" || url.username || url.password) return el("li", { text });
    return el("li", {}, el("a", { text, attrs: { href: url.href, target: "_blank", rel: "noopener noreferrer" } }));
  }

  function recommendationRow(rec, conditions, hooks) {
    const noLoan = rec.loan_won === 0;
    const apt = (rec.apt_nm || "-") + (rec.umd_nm ? " (" + rec.umd_nm + ")" : "");
    const product = noLoan
      ? el("span", { text: "대출 불필요(자기자금으로 가능)" })
      : el("span", {}, rec.product_name || "-",
        Lib.formatRate(rec.rate_min, rec.rate_max) === "-" ? null : el("small", { cls: "sub", text: "연 " + Lib.formatRate(rec.rate_min, rec.rate_max) }));
    const limit = noLoan ? "-" : badge(rec.limit_known === false ? "한도 미확인(심사 필요)" : "한도 확인됨",
      rec.limit_known === false ? "warn" : "ok");
    const host = el("div", { cls: "save-host" });
    const detail = el("tr", { cls: "save-row", props: { hidden: true } }, el("td", { attrs: { colspan: "10" } }, host));
    let opened = false;
    const button = el("button", {
      cls: "btn btn-small", text: "상담 일정 저장", props: { type: "button" }, attrs: { "aria-expanded": "false" },
      on: {
        click: () => {
          detail.hidden = !detail.hidden;
          button.setAttribute("aria-expanded", String(!detail.hidden));
          if (!opened && !detail.hidden) {
            opened = true;
            hooks.onOpenSave(rec, conditions, host);
          }
        },
      },
    });
    const main = el("tr", {},
      el("td", { text: apt }),
      el("td", { cls: "num", text: Number.isFinite(rec.area_m2) ? String(rec.area_m2) : "-" }),
      el("td", { cls: "num", text: Lib.formatWon(rec.deposit_won) }),
      el("td", { text: rec.contract_date || "-" }),
      el("td", { text: rec.company || "-" }),
      el("td", {}, product),
      el("td", { cls: "num", text: Lib.formatWon(rec.loan_won) }),
      el("td", { cls: "num", text: Lib.formatRange(rec.monthly_interest_min_won, rec.monthly_interest_max_won) }),
      el("td", {}, limit),
      el("td", {}, button));
    return [main, detail];
  }

  function recommendationTable(recs, conditions, hooks) {
    const heads = ["아파트(동)", "면적(㎡)", "보증금", "계약일", "은행", "상품", "대출액", "월 이자(최소~최대)", "한도", "일정"];
    const head = el("tr", {}, heads.map((h) => el("th", { text: h, attrs: { scope: "col" } })));
    const body = recs.flatMap((r) => recommendationRow(r, conditions, hooks));
    return tableWrap(el("table", { cls: "rec-table" }, el("caption", { cls: "sr-only", text: "전세 추천 후보" }),
      el("thead", {}, head), el("tbody", {}, body)));
  }

  /** 답변 카드. hooks.onOpenSave(rec, conditions, hostElement) 는 "상담 일정 저장"을 처음 열 때 한 번 불린다. */
  function renderAnswer(data, hooks) {
    const card = el("article", { cls: "answer-card" });
    if (data.error) {
      card.appendChild(el("div", { cls: "notice notice-error", attrs: { role: "alert" }, text: Lib.describeError(data.error) }));
    }
    if (data.text) {
      card.appendChild(el("div", { cls: "answer-text" }, data.text.split("\n").map((line) => el("p", { text: line }))));
    }
    const sources = (data.sources || []).filter((source) => source && Number.isInteger(source.number));
    if (sources.length) card.appendChild(section("인용 출처", el("ul", {}, sources.map(sourceRow))));
    if (data.error_notice) card.appendChild(el("div", { cls: "notice notice-warn", text: data.error_notice }));
    const questions = data.clarify_questions || [];
    if (questions.length) card.appendChild(section("확인이 필요해요", questions.map((q) => el("p", { cls: "question", text: q }))));
    const toolErrors = data.tool_errors || [];
    if (toolErrors.length) {
      card.appendChild(section("Tool 오류", el("p", {}, toolErrors.map((e) =>
        badge(Lib.toolLabel(e.tool) + " · " + (e.code || "오류"), "fail")))));
    }
    const recs = data.recommendations || [];
    if (recs.length) card.appendChild(section("추천 전세 후보", recommendationTable(recs, data.conditions || {}, hooks)));
    const criteria = Lib.criteriaLines(data.criteria);
    if (criteria.length) {
      card.appendChild(section("판단 기준", el("dl", { cls: "kv" },
        criteria.flatMap(([k, v]) => [el("dt", { text: k }), el("dd", { text: v })]))));
    }
    const base = Lib.baseRateLine(data.base_rate);
    if (base) card.appendChild(section("기준금리 참고", el("p", { text: base })));
    if ((data.data_notes || []).length) card.appendChild(section("데이터 안내", list(data.data_notes)));
    if ((data.excluded || []).length) {
      card.appendChild(section("제외한 후보와 사유", el("ul", {}, data.excluded.map((x) =>
        el("li", {}, el("strong", { text: String(x.target || "-") }), " — " + String(x.reason || x.reason_code || ""))))));
    }
    const evidence = (data.evidence || []).filter((e) => e && typeof e.summary === "string");
    if (evidence.length) {
      card.appendChild(section("근거", list(evidence.map((e) => Lib.toolLabel(e.tool) + ": " + e.summary))));
    }
    if (recs.length || (data.excluded || []).length) {
      card.appendChild(el("p", { cls: "attribution", attrs: { role: "note" }, text: Lib.FSS_ATTRIBUTION }));
    }
    card.appendChild(el("p", { cls: "disclaimer", attrs: { role: "note" }, text: data.disclaimer || Lib.DISCLAIMER }));
    return card;
  }

  function timelineItem(row) {
    if (row.kind === "separator") return el("li", { cls: "tl-sep", text: row.label });
    const seq = el("span", { cls: "tl-seq", text: String(row.seq) });
    if (row.kind === "tool_result") {
      const parts = [seq];
      if (row.ok !== null) parts.push(badge(row.ok ? "성공" : "실패", row.ok ? "ok" : "fail"));
      parts.push(el("span", { cls: "tl-label", text: row.label }));
      if (row.errorCode) parts.push(el("code", { cls: "tl-code", text: row.errorCode }));
      if (row.elapsedMs !== null) parts.push(el("span", { cls: "tl-ms", text: Math.round(row.elapsedMs) + "ms" }));
      return el("li", { cls: "tl-row tl-tool" + (row.failed ? " tl-fail" : "") }, parts);
    }
    return el("li", { cls: "tl-row tl-compact" + (row.failed ? " tl-fail" : "") }, seq, el("span", { cls: "tl-label", text: row.label }));
  }

  function renderTimeline(container, steps) {
    clear(container);
    const rows = Lib.buildTimeline(steps);
    if (!rows.length) {
      container.appendChild(el("p", { cls: "muted", text: "이번 요청에는 기록된 실행 단계가 없습니다." }));
      return;
    }
    container.appendChild(el("ol", { cls: "timeline" }, rows.map(timelineItem)));
  }

  function renderWaiting(container) {
    clear(container);
    container.appendChild(el("p", { cls: "waiting", text: "처리 중…", attrs: { role: "status" } }));
  }

  /** 시간이 겹치는 계획 경고(저장은 이미 끝났다). 겹침이 없으면 null. */
  function renderOverlaps(overlaps) {
    const lines = Lib.overlapLines(overlaps);
    if (!lines.length) return null;
    return el("div", { cls: "notice notice-warn", attrs: { role: "status" } },
      el("strong", { text: "시간이 겹치는 계획이 있습니다 (저장은 되었습니다)" }), list(lines));
  }

  root.Render = { renderAnswer, renderTimeline, renderWaiting, renderOverlaps };
})(window);
