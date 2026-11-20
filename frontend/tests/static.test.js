"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const ROOT = path.join(__dirname, "..");
const read = (f) => fs.readFileSync(path.join(ROOT, f), "utf8");
const sources = fs.readdirSync(ROOT).filter((f) => /\.(js|html)$/.test(f));
const pages = ["index.html", "plans.html", "logs.html"];

// 이 목록에 걸리는 코드는 사용자·외부 데이터를 마크업으로 해석할 수 있다.
const UNSAFE = [
  /innerHTML/, /outerHTML/, /insertAdjacentHTML/, /document\s*\.\s*write/, /\beval\s*\(/, /new\s+Function\b/,
  /set(Timeout|Interval)\s*\(\s*["'`]/, /\bon[a-z]+\s*=\s*["']/i, /javascript:/i,
];

function scan(text) {
  return UNSAFE.filter((re) => re.test(text)).map(String);
}

test("스캐너 자체 확인: 위험한 코드는 잡는다", () => {
  assert.ok(scan("el.innerHTML = x").length > 0);
  assert.ok(scan("node.insertAdjacentHTML('a', x)").length > 0);
  assert.ok(scan("document.write(x)").length > 0);
  assert.ok(scan("eval(x)").length > 0);
  assert.ok(scan('<button onclick="go()">').length > 0);
  assert.deepEqual(scan("el.textContent = x; document.createElement('p')"), []);
});

test("frontend/*.js, *.html 에 안전하지 않은 DOM 사용이 없다", () => {
  assert.ok(sources.length >= 8, `파일 수 ${sources.length}`);
  for (const f of sources) assert.deepEqual(scan(read(f)), [], f);
});

test("모든 페이지: lang=ko, title, viewport, 공통 내비게이션", () => {
  for (const p of pages) {
    const html = read(p);
    assert.match(html, /<html lang="ko"/, p);
    assert.match(html, /<title>[^<]+<\/title>/, p);
    assert.match(html, /name="viewport"/, p);
    for (const target of pages) assert.ok(html.includes(`href="${target}"`), `${p} -> ${target}`);
    assert.match(html, /aria-current="page"/, p);
  }
});

test("모든 페이지가 참조하는 로컬 스크립트·스타일 파일이 실제로 있다", () => {
  for (const p of pages) {
    const html = read(p);
    const refs = [...html.matchAll(/<(?:script|link)\b[^>]*?(?:src|href)="([^"]+)"/g)].map((m) => m[1])
      .filter((r) => !/^[a-z]+:/i.test(r) && !r.endsWith(".html"));
    assert.ok(refs.length >= 2, `${p} 참조 수`);
    for (const r of refs) assert.ok(fs.existsSync(path.join(ROOT, r)), `${p} 가 없는 파일 ${r} 를 참조`);
    assert.ok(refs.includes("style.css"), p);
    assert.ok(refs.includes("lib.js"), p);
    assert.ok(refs.includes("api.js"), p);
  }
});

test("페이지마다 자기 스크립트를 올린다", () => {
  assert.ok(read("index.html").includes('src="chat.js"'));
  assert.ok(read("plans.html").includes('src="plans.js"'));
  assert.ok(read("logs.html").includes('src="logs.js"'));
});

test("스크립트는 의존 순서대로(lib → api → dom → … → 페이지)", () => {
  for (const p of pages) {
    const srcs = [...read(p).matchAll(/<script[^>]*src="([^"]+)"/g)].map((m) => m[1]);
    assert.ok(srcs.indexOf("lib.js") < srcs.indexOf("api.js"), p);
    assert.ok(srcs.indexOf("api.js") < srcs.indexOf("dom.js"), p);
    assert.equal(srcs[srcs.length - 1], { "index.html": "chat.js", "plans.html": "plans.js", "logs.html": "logs.js" }[p]);
  }
});

test("대화 화면에 고정 면책 문구가 있고 lib 상수·백엔드 문구와 같다", () => {
  const { DISCLAIMER } = require("../lib.js");
  assert.ok(read("index.html").includes(DISCLAIMER));
  const respond = path.join(ROOT, "..", "backend", "app", "agent", "respond.py");
  if (fs.existsSync(respond)) {
    const py = fs.readFileSync(respond, "utf8").replace(/"\s*\n\s*"/g, "");
    assert.ok(py.includes(DISCLAIMER), "backend DISCLAIMER 와 달라졌다");
  }
});

test("대화 화면: 메시지 입력은 maxlength 500, 상태 영역은 aria-live", () => {
  const html = read("index.html");
  assert.match(html, /maxlength="500"/);
  assert.match(html, /aria-live="polite"/);
});

test("스크립트에 실제 키 값처럼 보이는 문자열이 없다", () => {
  for (const f of sources) {
    const t = read(f);
    assert.ok(!/serviceKey|authKey|api_key\s*=/i.test(t), f);
  }
});

test("상품 정보를 보여 주는 화면(대화·계획 관리)에 금감원 출처 문구가 고정으로 있다", () => {
  const { FSS_ATTRIBUTION } = require("../lib.js");
  assert.ok(read("index.html").includes(FSS_ATTRIBUTION), "index.html");
  assert.ok(read("plans.html").includes(FSS_ATTRIBUTION), "plans.html");
});
