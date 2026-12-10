// Headless smoke test for the Models page (renderModels in app/workstation/web/app.js): loads the real file against a
// permissive stub DOM, gives it the service's real /api/catalog document (written by the Python test to the path in
// argv[2]) and a running-model state, renders the page and prints what it drew. Fails on any exception.
// Run: node tests/js/models_smoke.mjs CATALOG.json   (no dependencies)
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const source = readFileSync(fileURLToPath(new URL("../../app/workstation/web/app.js", import.meta.url)), "utf8");
const catalog = JSON.parse(readFileSync(process.argv[2], "utf8"));

const elements = new Map();
const element = (key) => {
  if (!elements.has(key)) {
    const node = new Proxy({ innerHTML: "", textContent: "", style: {}, dataset: {}, classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } } }, {
      get: (target, prop) => prop in target ? target[prop]
        : prop === "querySelector" ? (selector) => element(`${key} ${selector}`)
        : prop === "querySelectorAll" ? () => []
        : prop === "content" ? { firstElementChild: element(`${key}#content`) }
        : () => {},
      set: (target, prop, value) => { target[prop] = value; return true; },
    });
    elements.set(key, node);
  }
  return elements.get(key);
};
const document = { querySelector: (s) => element(s), querySelectorAll: () => [], createElement: (t) => element(`new:${t}:${elements.size}`),
                   addEventListener() {}, body: element("body"), documentElement: element("html"), hidden: false };
const context = {
  document, console, JSON, Math, Date, Promise, Object, Array, String, Number, Map, Set, Intl, setInterval: () => 0, clearInterval() {},
  setTimeout: () => 0, clearTimeout() {}, requestAnimationFrame: () => 0, fetch: () => new Promise(() => {}),
  EventSource: class { constructor() {} close() {} addEventListener() {} }, location: { hash: "", search: "" },
  localStorage: { getItem: () => null, setItem() {} }, matchMedia: () => ({ matches: false, addEventListener() {} }),
  navigator: { clipboard: { writeText: async () => {} } }, addEventListener() {}, history: { replaceState() {} },
};
context.window = context;
vm.createContext(context);
vm.runInContext(source, context, { filename: "app.js" });
const model = catalog.models[0].id;
context.__catalog = catalog;
vm.runInContext(`
  S.catalog = __catalog; S.model = "${model}"; S.modelTab = null;
  S.state = { running_models: ["${model}"], models: { "${model}": { running: true, splash: { since_start: { draft_acceptance_rate: 0.43 } } } } };
  S.system = { memory: { available_bytes: 40 * 2 ** 30 } };
  renderModels();
`, context);
const html = element("#view-models").innerHTML;
const storage = html.slice(html.indexOf("<h2>Storage"), html.indexOf("Measured quality"));
console.log(JSON.stringify({ length: html.length, sections: [...html.matchAll(/<h2[^>]*>([^<]+)/g)].map((m) => m[1].trim()), storage,
                             bad: ["undefined", "NaN", "[object Object]"].filter((b) => html.includes(b)) }));
