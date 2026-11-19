"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const http = require("node:http");
const Api = require("../api.js");

// 이 파일의 서버는 모두 127.0.0.1 의 임시 포트에서 도는 테스트용 스텁이다(실제 백엔드·외부망 접속 없음).
function handler(req, res) {
  const chunks = [];
  req.on("data", (c) => chunks.push(c));
  req.on("end", () => {
    const body = Buffer.concat(chunks).toString("utf8");
    const send = (status, text, type = "application/json") => {
      res.writeHead(status, { "Content-Type": type });
      res.end(text);
    };
    switch (req.url) {
      case "/ok": return send(200, JSON.stringify({ a: 1 }));
      case "/echo":
        return send(200, JSON.stringify({ method: req.method, ctype: req.headers["content-type"] || null, body }));
      case "/nf": return send(404, JSON.stringify({ detail: "그런 계획이 없습니다." }));
      case "/v": return send(422, JSON.stringify({ detail: [{ loc: ["body", "title"], msg: "m", type: "t" }] }));
      case "/bad": return send(200, "<html>not json</html>", "text/html");
      case "/boom": return send(500, "Traceback: secret http://x?key=SECRET", "text/plain");
      case "/empty": res.writeHead(204); return res.end();
      case "/slow": return undefined;   // 일부러 응답하지 않는다
      default: return send(404, JSON.stringify({ detail: "x" }));
    }
  });
}

async function withServer(fn) {
  const server = http.createServer(handler);
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  const base = `http://127.0.0.1:${server.address().port}`;
  try {
    await fn(base);
  } finally {
    server.closeAllConnections();
    await new Promise((r) => server.close(r));
  }
}

test("API_BASE 는 로컬 백엔드 한 곳", () => {
  assert.equal(Api.API_BASE, "http://localhost:8000");
});

test("apiFetch: 성공", async () => {
  await withServer(async (base) => {
    const r = await Api.apiFetch("/ok", { base });
    assert.deepEqual(r, { ok: true, status: 200, data: { a: 1 }, error: null });
  });
});

test("apiFetch: JSON 본문은 객체를 직렬화하고 Content-Type 을 붙인다", async () => {
  await withServer(async (base) => {
    const r = await Api.apiFetch("/echo", { base, method: "POST", body: { message: "안녕" } });
    assert.equal(r.ok, true);
    assert.equal(r.data.method, "POST");
    assert.match(r.data.ctype, /^application\/json/);
    assert.deepEqual(JSON.parse(r.data.body), { message: "안녕" });
    const g = await Api.apiFetch("/echo", { base });
    assert.equal(g.data.ctype, null);
  });
});

test("apiFetch: 204 는 data null 로 성공", async () => {
  await withServer(async (base) => {
    const r = await Api.apiFetch("/empty", { base, method: "DELETE" });
    assert.deepEqual(r, { ok: true, status: 204, data: null, error: null });
  });
});

test("apiFetch: 4xx JSON 오류 → 친절한 문구(서버 원문 없음)", async () => {
  await withServer(async (base) => {
    const nf = await Api.apiFetch("/nf", { base });
    assert.equal(nf.ok, false);
    assert.equal(nf.status, 404);
    assert.equal(nf.data, null);
    assert.equal(nf.error.code, "NOT_FOUND");
    assert.equal(nf.error.message, "찾는 항목이 없습니다. 이미 삭제되었을 수 있어요.");
    const v = await Api.apiFetch("/v", { base });
    assert.equal(v.error.code, "VALIDATION");
    assert.equal(v.error.message, "입력값을 확인해 주세요: 제목");
  });
});

test("apiFetch: 5xx 비 JSON 본문은 노출하지 않는다", async () => {
  await withServer(async (base) => {
    const r = await Api.apiFetch("/boom", { base });
    assert.equal(r.ok, false);
    assert.equal(r.error.code, "SERVER");
    assert.equal(r.error.message, "서버에 문제가 생겼습니다. 잠시 후 다시 시도해 주세요.");
    assert.ok(!JSON.stringify(r).includes("SECRET"));
  });
});

test("apiFetch: 2xx 인데 JSON 이 아니면 BAD_RESPONSE", async () => {
  await withServer(async (base) => {
    const r = await Api.apiFetch("/bad", { base });
    assert.equal(r.ok, false);
    assert.equal(r.error.code, "BAD_RESPONSE");
    assert.equal(r.error.message, "서버 응답을 해석하지 못했습니다.");
    assert.ok(!JSON.stringify(r).includes("not json"));
  });
});

test("apiFetch: 연결 거부 → NETWORK (던지지 않는다)", async () => {
  const server = http.createServer(handler);
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  const base = `http://127.0.0.1:${server.address().port}`;
  await new Promise((r) => server.close(r));   // 포트를 닫아 연결 거부를 만든다
  const r = await Api.apiFetch("/ok", { base });
  assert.equal(r.ok, false);
  assert.equal(r.status, 0);
  assert.equal(r.data, null);
  assert.deepEqual(r.error, { code: "NETWORK", message: "서버에 연결할 수 없습니다. 백엔드가 실행 중인지 확인해 주세요." });
});

test("apiFetch: 시간 초과 → TIMEOUT", async () => {
  await withServer(async (base) => {
    const started = Date.now();
    const r = await Api.apiFetch("/slow", { base, timeoutMs: 80 });
    assert.equal(r.ok, false);
    assert.equal(r.error.code, "TIMEOUT");
    assert.equal(r.error.message, "응답이 너무 오래 걸립니다. 잠시 후 다시 시도해 주세요.");
    assert.ok(Date.now() - started < 5000);
  });
});

test("기본 시간 제한은 90초", () => {
  assert.equal(Api.DEFAULT_TIMEOUT_MS, 90000);
});
