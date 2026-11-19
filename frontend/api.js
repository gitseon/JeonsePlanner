/* 백엔드 호출. apiFetch 는 절대 던지지 않고 항상 {ok, status, data, error} 를 돌려준다.
 * 오류 문구는 Lib.errorFromHttp / describeError 가 만든 한국어 안내뿐이다(서버 원문·URL·키는 노출하지 않는다). */
(function (root) {
  "use strict";

  const API_BASE = "http://localhost:8000";
  const DEFAULT_TIMEOUT_MS = 90000;
  const Lib = typeof window !== "undefined" ? window.Lib : require("./lib.js");

  function fail(status, error) {
    return { ok: false, status, data: null, error };
  }

  /**
   * options: method, body(객체면 JSON 으로 직렬화), timeoutMs(기본 90초).
   * options.base 는 테스트가 스텁 서버를 가리킬 때만 쓴다.
   */
  async function apiFetch(path, options) {
    const opts = options || {};
    const url = (opts.base || API_BASE) + path;
    const init = { method: opts.method || "GET", headers: {} };
    if (opts.body !== undefined && opts.body !== null) {
      init.body = typeof opts.body === "string" ? opts.body : JSON.stringify(opts.body);
      init.headers["Content-Type"] = "application/json";
    }
    const controller = new AbortController();
    init.signal = controller.signal;
    let timedOut = false;
    const timer = setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, opts.timeoutMs || DEFAULT_TIMEOUT_MS);
    try {
      const res = await fetch(url, init);
      const text = await res.text();   // 본문을 다 읽을 때까지 같은 타이머가 지킨다
      let body = null;
      let parsed = true;
      if (text) {
        try {
          body = JSON.parse(text);
        } catch (e) {
          parsed = false;
        }
      }
      if (res.ok) {
        if (!parsed) return fail(res.status, { code: "BAD_RESPONSE", message: Lib.describeError({ code: "BAD_RESPONSE" }) });
        return { ok: true, status: res.status, data: body, error: null };
      }
      return fail(res.status, Lib.errorFromHttp(res.status, parsed ? body : null));
    } catch (e) {
      const code = timedOut ? "TIMEOUT" : "NETWORK";
      return fail(0, { code, message: Lib.describeError({ code }) });
    } finally {
      clearTimeout(timer);
    }
  }

  const api = { API_BASE, DEFAULT_TIMEOUT_MS, apiFetch };
  if (typeof window !== "undefined") root.Api = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : globalThis);
