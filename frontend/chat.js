/* 대화 화면 배선: 상태 점검 배너, 메시지 전송, 답변 카드·실행 과정 패널, 상담 일정 저장. */
(function () {
  "use strict";
  const { el, clear } = Dom;
  const SESSION_KEY = "jeonse.sessionId";
  const sessionStore = () => window.sessionStorage;   // 차단된 브라우저에서는 접근 자체가 던진다 → safeStorage* 가 감싼다

  const messages = document.getElementById("messages");
  const form = document.getElementById("chat-form");
  const input = document.getElementById("message");
  const sendBtn = document.getElementById("send");
  const status = document.getElementById("send-status");
  const execPanel = document.getElementById("exec-body");
  const execSummary = document.getElementById("exec-summary");
  const banners = document.getElementById("banners");
  let sessionId = Lib.safeStorageGet(sessionStore, SESSION_KEY) || null;
  let busy = false;

  function addBubble(role, ...children) {
    const bubble = el("div", { cls: "bubble bubble-" + role }, children);
    messages.appendChild(bubble);
    if (bubble.scrollIntoView) bubble.scrollIntoView({ block: "nearest" });
    return bubble;
  }

  function setBusy(on) {
    busy = on;
    sendBtn.disabled = on;
    sendBtn.textContent = on ? "처리 중…" : "보내기";
    status.textContent = on ? "처리 중…" : "";
  }

  // ---------- 상담 일정 저장 ----------
  function openSaveForm(rec, conditions, host) {
    const base = Lib.recommendationToPlanFields(rec, conditions);
    const planForm = PlanForm.build({
      fields: ["schedule_date", "start_time", "end_time", "memo"], base, submitLabel: "일정 저장",
      onCancel: () => { host.parentElement.parentElement.hidden = true; },
      onSubmit: async (values) => {
        const r = await Api.apiFetch("/api/plans", { method: "POST", body: Lib.planToPayload(values) });
        if (!r.ok) return { ok: false, message: r.error.message };
        clear(host);
        host.appendChild(el("p", { cls: "notice notice-ok", attrs: { role: "status" },
          text: "저장됨 (#" + Lib.shortId(r.data.plan.id) + ") — " + r.data.plan.title }));
        const warn = Render.renderOverlaps(r.data.overlaps);
        if (warn) host.appendChild(warn);
        host.appendChild(el("a", { text: "계획 관리에서 보기", attrs: { href: "plans.html" } }));
        return { ok: true };
      },
    });
    host.appendChild(planForm);
  }

  // ---------- 전송 ----------
  async function send(text) {
    addBubble("user", el("p", { text }));
    setBusy(true);
    Render.renderWaiting(execPanel);
    execSummary.textContent = "";
    const body = { message: text };
    if (sessionId) body.session_id = sessionId;
    const r = await Api.apiFetch("/api/chat", { method: "POST", body });
    setBusy(false);
    if (!r.ok) {
      addBubble("assistant", el("div", { cls: "notice notice-error", attrs: { role: "alert" }, text: r.error.message }));
      clear(execPanel).appendChild(el("p", { cls: "muted", text: "실행 과정을 가져오지 못했습니다." }));
      return;
    }
    const data = r.data;
    if (data.session_id) {
      sessionId = data.session_id;
      Lib.safeStorageSet(sessionStore, SESSION_KEY, sessionId);
    }
    addBubble("assistant", Render.renderAnswer(data, { onOpenSave: openSaveForm }));
    Render.renderTimeline(execPanel, data.steps);
    execSummary.textContent = data.replans > 0 ? "재계획 " + data.replans + "회" : "";
    if (data.error) execSummary.textContent = "오류로 중단됨";
  }

  form.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const text = input.value.trim();
    if (busy || !text) return;
    input.value = "";
    send(text);
  });

  input.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) {   // 한글 조합 중 Enter 는 전송이 아니다
      ev.preventDefault();
      form.requestSubmit();
    }
  });

  document.getElementById("new-chat").addEventListener("click", () => {
    if (busy) return;
    sessionId = null;
    Lib.safeStorageSet(sessionStore, SESSION_KEY, "");
    clear(messages);
    clear(execPanel).appendChild(el("p", { cls: "muted", text: "메시지를 보내면 실행 과정이 여기에 표시됩니다." }));
    execSummary.textContent = "";
    input.focus();
  });

  // ---------- 시작 시 설정 상태 점검 ----------
  async function loadHealth() {
    const r = await Api.apiFetch("/api/health");
    const list = Lib.healthBanners(r.ok ? r.data : null);
    clear(banners);
    for (const text of list) {
      banners.appendChild(el("div", { cls: "notice " + (r.ok ? "notice-warn" : "notice-error"), text }));
    }
  }

  loadHealth();
})();
