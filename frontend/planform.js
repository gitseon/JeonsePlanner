/* 계획 입력 폼(대화 화면의 "상담 일정 저장"과 계획 관리의 인라인 수정이 함께 쓴다). */
(function (root) {
  "use strict";
  const { el } = root.Dom;
  const Lib = root.Lib;

  const FIELD = {
    title: { label: "제목", type: "text", required: true, maxlength: 100 },
    schedule_date: { label: "날짜", type: "date", required: true },
    start_time: { label: "시작 시각", type: "time" },
    end_time: { label: "종료 시각", type: "time" },
    memo: { label: "메모", type: "text", maxlength: 500 },
  };
  let seq = 0;

  /**
   * opts.fields: 보여 줄 필드 키 배열(FIELD 의 키). opts.base: 폼에 없지만 함께 보낼 값(제목·아파트 등).
   * opts.values: 입력 초기값. opts.onSubmit(values) → Promise<{ok, message}>: 실패하면 message 를 폼 아래에 보여 준다.
   */
  function build(opts) {
    const uid = "pf" + (++seq);
    const inputs = {};
    const errorEls = {};
    const formError = el("p", { cls: "form-error", attrs: { role: "alert" } });
    const submit = el("button", { cls: "btn btn-primary", text: opts.submitLabel || "저장", props: { type: "submit" } });
    const rows = opts.fields.map((key) => {
      const f = FIELD[key];
      const id = uid + "-" + key;
      const input = el("input", { attrs: { id, name: key, "aria-describedby": id + "-err" }, props: { type: f.type } });
      if (f.maxlength) input.maxLength = f.maxlength;
      if (f.required) input.required = true;
      input.value = (opts.values && opts.values[key]) || "";
      inputs[key] = input;
      errorEls[key] = el("span", { cls: "field-error", attrs: { id: id + "-err" } });
      return el("div", { cls: "field" },
        el("label", { attrs: { for: id }, text: f.label + (f.required ? " (필수)" : "") }), input, errorEls[key]);
    });
    const buttons = [submit];
    if (opts.onCancel) {
      buttons.push(el("button", { cls: "btn", text: "취소", props: { type: "button" }, on: { click: opts.onCancel } }));
    }
    const form = el("form", { cls: "plan-form", attrs: { novalidate: "" } }, el("div", { cls: "field-row" }, rows),
      formError, el("div", { cls: "btn-row" }, buttons));

    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const values = { ...(opts.base || {}) };
      for (const key of opts.fields) values[key] = inputs[key].value;
      const check = Lib.validatePlanForm(values);
      for (const key of opts.fields) errorEls[key].textContent = check.errors[key] || "";
      const hidden = Object.keys(check.errors).filter((k) => !opts.fields.includes(k));
      formError.textContent = hidden.length ? hidden.map((k) => check.errors[k]).join(" ") : "";
      if (!check.ok) return;
      submit.disabled = true;
      submit.textContent = "저장 중…";
      let result;
      try {
        result = await opts.onSubmit(values);
      } finally {
        submit.disabled = false;
        submit.textContent = opts.submitLabel || "저장";
      }
      if (result && result.ok === false) formError.textContent = result.message || "";
    });
    return form;
  }

  if (typeof window !== "undefined") root.PlanForm = { build };
})(window);
