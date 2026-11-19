/* DOM 조립 도우미. 모든 텍스트는 createElement·textContent 로만 넣는다(마크업 해석 없음). */
(function (root) {
  "use strict";

  /**
   * el("p", {cls: "x", text: "안녕", attrs: {role: "alert"}, props: {disabled: true}, on: {click: fn}}, child1, child2)
   * 자식은 Node·문자열·배열·null 모두 허용한다(문자열은 텍스트 노드, null 은 건너뜀).
   */
  function el(tag, opts, ...children) {
    const node = document.createElement(tag);
    const o = opts || {};
    if (o.cls) node.className = o.cls;
    if (o.text !== undefined && o.text !== null) node.textContent = String(o.text);
    for (const [k, v] of Object.entries(o.attrs || {})) {
      if (/^on/i.test(k)) continue;   // 이벤트 핸들러 속성은 만들지 않는다
      node.setAttribute(k, String(v));
    }
    for (const [k, v] of Object.entries(o.props || {})) node[k] = v;
    for (const [k, fn] of Object.entries(o.on || {})) node.addEventListener(k, fn);
    append(node, children);
    return node;
  }

  function append(node, children) {
    for (const c of children) {
      if (c === null || c === undefined || c === false) continue;
      if (Array.isArray(c)) append(node, c);
      else node.appendChild(typeof c === "string" || typeof c === "number" ? document.createTextNode(String(c)) : c);
    }
  }

  function clear(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
    return node;
  }

  /** kind: ok | fail | warn | info | muted */
  function badge(text, kind) {
    return el("span", { cls: "badge badge-" + (kind || "info"), text });
  }

  function tableWrap(table) {
    return el("div", { cls: "table-wrap", attrs: { tabindex: "0", role: "region", "aria-label": "표(좌우로 스크롤)" } }, table);
  }

  const dom = { el, clear, badge, tableWrap };
  if (typeof window !== "undefined") root.Dom = dom;
  if (typeof module !== "undefined" && module.exports) module.exports = dom;
})(typeof window !== "undefined" ? window : globalThis);
