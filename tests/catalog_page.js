// 색인 화면(docs/catalog.html)의 자바스크립트를 브라우저 없이 돌려 본다. 쓰는 법: node catalog_page.js <저장소 폴더> <동작.json>
// 동작: [{"set":{"id":값}, "tag":"꼬리표", "cols":"저장소/폴더"} …] 마다 화면에 나온 것을 한 줄 JSON 으로 적는다.
const fs = require("fs"), path = require("path"), vm = require("vm");
const [root, stepsFile] = process.argv.slice(2);
const html = fs.readFileSync(path.join(root, "docs", "catalog.html"), "utf8");
const code = html.match(/<script>([\s\S]*)<\/script>/)[1];
const decode = s => s.replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&");
class El {
  constructor() { Object.assign(this, { value: "", checked: false, hidden: false, innerHTML: "", _t: "", kids: [], on: {}, attrs: {}, dataset: {} }); }
  set textContent(v) { this._t = String(v); } get textContent() { return this._t; }
  appendChild(k) { this.kids.push(k); } after(k) { this.next = k; } remove() { this.gone = true; }
  setAttribute(k, v) { this.attrs[k] = String(v); } addEventListener(e, f) { this.on[e] = f; }
  closest() { return this; } get parentNode() { return { querySelector: () => null }; }
}
const els = {}, asked = [];
for (const m of html.matchAll(/ id="([^"]+)"(?: checked)?/g)) els[m[1]] = new El();
const ctx = { console, Promise, Map, Set, URL, location: { hostname: "localhost" },
  document: { getElementById: id => { if (!els[id]) throw new Error("화면에 없는 id " + id); return els[id]; }, createElement: () => new El() },
  fetch: async u => { asked.push(u); const p = path.join(root, "docs", u); const t = fs.readFileSync(p, "utf8"); return { ok: true, status: 200, json: async () => JSON.parse(t), text: async () => t }; } };
vm.createContext(ctx); vm.runInContext(code, ctx);
const rest = () => new Promise(r => setTimeout(r, 30));
(async () => {
  for (let i = 0; i < 100 && !els.count.textContent; i++) await rest();
  for (const s of JSON.parse(fs.readFileSync(stepsFile, "utf8"))) {
    for (const [id, v] of Object.entries(s.set || {})) { typeof v === "boolean" ? els[id].checked = v : els[id].value = v; await els[id].on.input({}); }
    if (s.tag) { const b = new El(); b.dataset.t = s.tag; els.tags.on.click({ target: b }); }
    let cols = null;
    if (s.cols) { const b = new El(); b.dataset.k = s.cols; els.rows.on.click({ target: b }); for (let i = 0; i < 50 && (!b.next || b.next.textContent === "읽는 중…"); i++) await rest(); cols = b.next.textContent; }
    const t = els.rows.innerHTML;
    console.log(JSON.stringify({ 수: els.count.textContent, 줄: [...t.matchAll(/<small>([^<·]+) · ([^<· ]+)/g)].map(m => decode(m[1].trim() + "/" + m[2].trim())), 글: s.html ? t : undefined, 칸: cols, 읽은: [...asked], 연도: els.fYear.kids.map(k => k.textContent), 꼬리표: s.html ? els.tags.innerHTML : undefined }));
  }
})();
