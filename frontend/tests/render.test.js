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
        addEventListener() {},                       // 추천 행의 '상담 일정 저장' 버튼이 쓴다(이 테스트에서는 누르지 않는다)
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

const ATTRIBUTION = "금융상품통합비교공시시스템(금융감독원) 금융회사 상품정보";

function attributionNotes(card) {
  return find(card, "p").filter((p) => p.className === "attribution" || p.attrs.class === "attribution");
}

function textOf(node) {
  return (node.textContent || "") + node.children.map(textOf).join("");
}

test("추천이 있는 답변에는 금감원 출처 문구를 표시한다", () => {
  const card = renderAnswer({ recommendations: [{ apt_nm: "래미안", deposit_won: 300000000 }], text: "추천" });
  const notes = attributionNotes(card);
  assert.equal(notes.length, 1);
  assert.ok(textOf(notes[0]).includes(ATTRIBUTION));
});

test("제외 목록만 있어도(상품 이름이 나올 수 있다) 출처 문구를 표시한다", () => {
  const card = renderAnswer({ excluded: [{ target: "분할상환 상품", reason: "월 이자를 계산할 수 없다" }] });
  assert.equal(attributionNotes(card).length, 1);
});

test("상품 정보가 없는 답변(사용법·되묻기·규정)에는 출처 문구를 붙이지 않는다", () => {
  assert.equal(attributionNotes(renderAnswer({ text: "안녕하세요" })).length, 0);
  assert.equal(attributionNotes(renderAnswer({ clarify_questions: ["자기자금이 얼마인가요?"] })).length, 0);
  assert.equal(attributionNotes(renderAnswer({ sources: [] })).length, 0);
});
