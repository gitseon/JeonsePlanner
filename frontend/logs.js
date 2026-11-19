/* 실행 로그 화면: 세션 목록 → 상세 이벤트(seq 순) → 삭제. 조회·삭제만 있고 수정 UI 는 없다. */
(function () {
  "use strict";
  const { el, clear, badge, tableWrap } = Dom;
  const listBody = document.getElementById("logs-body");
  const detail = document.getElementById("log-detail");
  const notice = document.getElementById("logs-notice");
  let openId = null;
  let detailRequest = 0;
  const verdictLabels = { normal: "정상", anomaly: "이상 징후", undetermined: "판정 불가" };

  function say(kind, text) {
    clear(notice);
    if (text) notice.appendChild(el("div", { cls: "notice notice-" + kind, attrs: { role: kind === "error" ? "alert" : "status" }, text }));
  }

  function typeBadge(type) {
    return badge(type, type === "error" ? "fail" : type === "replan" ? "warn" : "muted");
  }

  function renderVerdict(response) {
    const panel = el("section", { cls: "block" }, el("h3", { text: "최근 실행 판정" }));
    if (!response.ok) {
      panel.appendChild(el("p", { cls: "muted", text: response.error.message }));
      return panel;
    }
    const { verdict, warnings, diagnosis } = response.data;
    panel.appendChild(badge(verdictLabels[verdict] || verdictLabels.undetermined,
      verdict === "anomaly" ? "warn" : verdict === "normal" ? "ok" : "muted"));
    if (warnings.length) {
      panel.appendChild(el("ul", {}, warnings.map((warning) =>
        el("li", {}, el("code", { text: warning.kind }), " " + warning.detail))));
    }
    if (diagnosis) {
      panel.appendChild(el("h4", { text: "원인 진단" }));
      panel.appendChild(el("p", { text: diagnosis }));
    }
    return panel;
  }

  async function showDetail(id) {
    openId = id;
    const request = ++detailRequest;
    clear(detail);
    detail.appendChild(el("p", { cls: "waiting", text: "불러오는 중…", attrs: { role: "status" } }));
    const endpoint = "/api/logs/" + encodeURIComponent(id);
    const verdict = await Api.apiFetch(endpoint + "/verdict");
    if (request !== detailRequest || openId !== id) return;
    const r = await Api.apiFetch(endpoint);
    if (request !== detailRequest || openId !== id) return;
    clear(detail);
    if (!r.ok) {
      detail.appendChild(el("div", { cls: "notice notice-error", attrs: { role: "alert" }, text: r.error.message }));
      return;
    }
    const events = r.data.slice().sort((a, b) => a.seq - b.seq);
    const rows = events.map((e) => el("tr", {},
      el("td", { cls: "num", text: String(e.seq) }),
      el("td", { text: e.ts }),
      el("td", {}, typeBadge(e.type)),
      el("td", { text: e.step || "-" }),
      el("td", {}, el("pre", { cls: "payload", text: JSON.stringify(e.payload, null, 2) }))));
    detail.appendChild(el("h2", { text: "세션 " + id + " — 이벤트 " + events.length + "건" }));
    detail.appendChild(renderVerdict(verdict));
    detail.appendChild(tableWrap(el("table", { cls: "log-table" }, el("caption", { cls: "sr-only", text: "세션 실행 이벤트" }),
      el("thead", {}, el("tr", {}, ["seq", "시각", "type", "step", "payload"].map((h) => el("th", { text: h, attrs: { scope: "col" } })))),
      el("tbody", {}, rows))));
  }

  async function remove(id) {
    if (!window.confirm("세션 " + id + " 의 실행 로그를 삭제할까요? 되돌릴 수 없습니다.")) return;
    const r = await Api.apiFetch("/api/logs/" + encodeURIComponent(id), { method: "DELETE" });
    if (openId === id) {
      openId = null;
      clear(detail);
    }
    await reload();
    if (r.ok) say("ok", "삭제했습니다.");
    else say("error", r.error.message);
  }

  function sessionRow(s) {
    return el("tr", {},
      el("td", {}, el("button", { cls: "link-btn", text: s.session_id, props: { type: "button" },
        attrs: { "aria-label": "세션 " + s.session_id + " 상세 보기" }, on: { click: () => showDetail(s.session_id) } })),
      el("td", { text: s.started_at }), el("td", { text: s.ended_at }),
      el("td", { cls: "num", text: String(s.event_count) }), el("td", { cls: "num", text: String(s.replans) }),
      el("td", { cls: "actions" }, el("button", { cls: "btn btn-small btn-danger", text: "삭제", props: { type: "button" },
        attrs: { "aria-label": "세션 " + s.session_id + " 삭제" }, on: { click: () => remove(s.session_id) } })));
  }

  async function reload() {
    const r = await Api.apiFetch("/api/logs");
    clear(listBody);
    if (!r.ok) {
      listBody.appendChild(el("div", { cls: "notice notice-error", attrs: { role: "alert" } }, el("span", { text: r.error.message + " " }),
        el("button", { cls: "btn btn-small", text: "다시 불러오기", props: { type: "button" }, on: { click: reload } })));
      return;
    }
    if (!r.data.length) {
      listBody.appendChild(el("p", { cls: "empty", text: "저장된 실행 로그가 없습니다. 대화 화면에서 요청을 보내면 기록됩니다." }));
      return;
    }
    listBody.appendChild(tableWrap(el("table", { cls: "log-table" }, el("caption", { cls: "sr-only", text: "로그가 있는 세션" }),
      el("thead", {}, el("tr", {}, ["세션 ID", "시작", "종료", "이벤트 수", "재계획 수", "작업"].map((h) =>
        el("th", { text: h, attrs: { scope: "col" } })))),
      el("tbody", {}, r.data.map(sessionRow)))));
  }

  reload();
})();
