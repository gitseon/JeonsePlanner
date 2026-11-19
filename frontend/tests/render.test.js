const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const Lib = require("../lib.js");

function renderAnswer(data) {
  const document = {
    createElement(tag) {
      return {
        tag, attrs: {}, children: [],
        setAttribute(name, value) { this.attrs[name] = value; },
        appendChild(child) { this.children.push(child); },
      };
    },
    createTextNode(text) { return { textContent: text, children: [] }; },
  };
  const context = vm.createContext({ window: { Lib }, document, URL });
  for (const file of ["dom.js", "render.js"]) {
    vm.runInContext(fs.readFileSync(path.join(__dirname, "..", file), "utf8"), context);
  }
  return context.window.Render.renderAnswer(data, {});
}

function find(node, tag) {
  return [...(node.tag === tag ? [node] : []), ...node.children.flatMap((child) => find(child, tag))];
}

test("규정 답변은 인용 번호와 출처를 표시하고 HTTPS URL만 링크한다", () => {
  const url = "https://www.law.go.kr/법령/예시";
  const card = renderAnswer({ sources: [
    { number: 2, title: "법령 제목", articles: "제4조", source_type: "법령 본문", url },
    { number: 5, title: "링크 없는 출처", url: "javascript:alert(1)" },
  ] });

  assert.deepEqual(find(card, "h3").map((node) => node.textContent), ["인용 출처"]);
  assert.deepEqual(find(card, "a").map((node) => node.attrs.href), [new URL(url).href]);
  assert.equal(find(card, "a")[0].textContent, "[근거 2] 법령 제목 · 제4조 · 법령 본문");
  assert.equal(find(card, "li")[1].textContent, "[근거 5] 링크 없는 출처");
});

test("인용 출처가 없는 응답에는 출처 섹션을 추가하지 않는다", () => {
  assert.deepEqual(find(renderAnswer({ sources: [] }), "h3"), []);
});
