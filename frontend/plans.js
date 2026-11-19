/* 계획 관리 화면: 목록 조회, 인라인 수정(PUT), 삭제(확인 후 DELETE). 변경이 성공하면 곧바로 다시 조회해 그린다. */
(function () {
  "use strict";
  const { el, clear, badge, tableWrap } = Dom;
  const body = document.getElementById("plans-body");
  const notice = document.getElementById("plans-notice");
  const HEADS = ["ID", "제목", "날짜", "시간", "아파트", "상품", "대출액", "월 이자", "메모", "생성일", "작업"];
  const EDIT_FIELDS = ["title", "schedule_date", "start_time", "end_time", "memo"];
  let editingId = null;

  function say(kind, text, extra) {
    clear(notice);
    if (!text) return;
    notice.appendChild(el("div", { cls: "notice notice-" + kind, attrs: { role: kind === "error" ? "alert" : "status" } },
      el("span", { text }), extra || null));
  }

  async function reload() {
    const r = await Api.apiFetch("/api/plans");
    clear(body);
    if (!r.ok) {
      body.appendChild(el("div", { cls: "notice notice-error", attrs: { role: "alert" } }, el("span", { text: r.error.message + " " }),
        el("button", { cls: "btn btn-small", text: "다시 불러오기", props: { type: "button" }, on: { click: reload } })));
      return;
    }
    render(r.data);
  }

  async function saveEdit(plan, values) {
    const payload = Lib.planToPayload({ ...plan, ...values });
    const r = await Api.apiFetch("/api/plans/" + encodeURIComponent(plan.id), { method: "PUT", body: payload });
    if (!r.ok) return { ok: false, message: r.error.message };
    editingId = null;
    await reload();
    say("ok", "수정했습니다 (#" + Lib.shortId(plan.id) + ").", Render.renderOverlaps(r.data.overlaps));
    return { ok: true };
  }

  async function remove(plan) {
    if (!window.confirm("'" + plan.title + "' 계획을 삭제할까요? 되돌릴 수 없습니다.")) return;
    const r = await Api.apiFetch("/api/plans/" + encodeURIComponent(plan.id), { method: "DELETE" });
    if (editingId === plan.id) editingId = null;
    await reload();
    if (r.ok) say("ok", "삭제했습니다 (#" + Lib.shortId(plan.id) + ").");
    else say("error", r.error.message);
  }

  function money(v) {
    return el("td", { cls: "num", text: Lib.formatWon(v) });
  }

  function planRow(plan) {
    const actions = el("td", { cls: "actions" },
      el("button", { cls: "btn btn-small", text: "수정", props: { type: "button" },
        attrs: { "aria-label": plan.title + " 수정" }, on: { click: () => { editingId = plan.id; reload(); } } }),
      el("button", { cls: "btn btn-small btn-danger", text: "삭제", props: { type: "button" },
        attrs: { "aria-label": plan.title + " 삭제" }, on: { click: () => remove(plan) } }));
    return el("tr", {},
      el("td", {}, el("code", { text: Lib.shortId(plan.id), attrs: { title: plan.id } })),
      el("td", { text: plan.title }),
      el("td", { text: plan.schedule_date }),
      el("td", { text: Lib.formatPlanTime(plan) }),
      el("td", { text: plan.apt_nm ? plan.apt_nm + (plan.gu ? " (" + plan.gu + ")" : "") : "-" }),
      el("td", { text: plan.product_name || "-" }),
      money(plan.loan_won), money(plan.monthly_interest_won),
      el("td", { cls: "memo", text: plan.memo || "-" }),
      el("td", { text: Lib.formatCreated(plan.created_at) }),
      actions);
  }

  function editRow(plan) {
    const form = PlanForm.build({
      fields: EDIT_FIELDS, values: plan, submitLabel: "수정 저장",
      onCancel: () => { editingId = null; reload(); },
      onSubmit: (values) => saveEdit(plan, values),
    });
    return el("tr", { cls: "save-row" }, el("td", { attrs: { colspan: String(HEADS.length) } },
      el("p", { cls: "muted", text: "수정 중: " + plan.title }), form));
  }

  function render(plans) {
    if (!plans.length) {
      body.appendChild(el("p", { cls: "empty", text: "저장된 계획이 없습니다. 대화 화면에서 추천 후보의 '상담 일정 저장'을 눌러 추가해 보세요." }));
      return;
    }
    const rows = plans.flatMap((p) => (p.id === editingId ? [planRow(p), editRow(p)] : [planRow(p)]));
    body.appendChild(el("p", { cls: "muted" }, badge(plans.length + "건", "info")));
    body.appendChild(tableWrap(el("table", { cls: "plans-table" }, el("caption", { cls: "sr-only", text: "저장된 상담 계획" }),
      el("thead", {}, el("tr", {}, HEADS.map((h) => el("th", { text: h, attrs: { scope: "col" } })))),
      el("tbody", {}, rows))));
  }

  reload();
})();
