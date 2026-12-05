// Runs a stepper fragment's script against a stub DOM: node js_smoke.js <fragment.html> [--damaged] [--show]
// Prints "OK <steps> <rows-of-each-step>", or with --damaged "DAMAGED <code panel text>", or throws.
// Works on tours (Prev/Next) and on live cards (a data "stop", no Prev/Next). --show adds, after the OK line:
// "header <text>" (live), "vars <k> <label>" per step with a label, "prompt <text>" per prompt sent, in order,
// and for a live card a last line "stop button set apart".
const fs = require("fs");
const src = fs.readFileSync(process.argv[2], "utf8");
const expectDamaged = process.argv.includes("--damaged");
const showAll = process.argv.includes("--show");
const MSG = "Data damaged in transport. Ask Claude to render this tour again.";
const ids = {};
function stub(id) {
  const e = { id, style: {}, children: [], textContent: "", attrs: {}, listeners: {},
    setAttribute(k, v) { this.attrs[k] = v; }, getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
    appendChild(c) { this.children.push(c); return c; },
    replaceChildren() { this.children = []; }, addEventListener(t, f) { this.listeners[t] = f; } };
  return e;
}
for (const m of src.matchAll(/id="([^"]+)"/g)) ids[m[1]] = stub(m[1]);
const data = src.match(/<script type="text\/plain" id="([^"]+)" data-sum="([0-9a-f]*)">([^<]*)<\/script>/);
ids[data[1]].textContent = data[3];
ids[data[1]].attrs["data-sum"] = data[2];
const prompts = [];
global.document = { getElementById: (i) => ids[i], createElement: (t) => stub(t) };
global.sendPrompt = (t) => prompts.push(t);
const code = src.match(/<script>([\s\S]*?)<\/script>/)[1];
new Function(code)();
const W = Object.keys(ids).find((k) => /^walk-w[0-9a-f]+$/.test(k));
const part = (name) => ids[W.replace("walk-", "walk-" + name + "-")];
const panel = part("code");
const root = ids[W];
const live = !part("prev");
const key = (k) => { if (root.listeners.keydown) root.listeners.keydown({ key: k, preventDefault() {} }); };
if (expectDamaged) {
  if (panel.textContent !== MSG || panel.children.length) throw new Error("no damage message: " + panel.textContent);
  key("ArrowRight");
  if (panel.textContent !== MSG) throw new Error("navigation cleared the damage message");
  console.log("DAMAGED", panel.textContent);
  process.exit(0);
}
if (panel.textContent === MSG) throw new Error("intact data reported as damaged");
const spec = JSON.parse(Buffer.from(data[3].replace(/\s/g, ""), "base64").toString("utf8"));
const n = spec.steps.length;
const rowsOf = () => (panel.children[0] ? panel.children[0].children : []);
const deeperOf = () => part("jumps").children.find((b) => b.textContent === "Explain deeper ↗");
const out = [];
const rows = [];
for (let i = 0; i < n; i++) {
  const s = spec.steps[i];
  rows.push(rowsOf().length);
  if (s.vars_label) {
    const shown = part("vars").children.map((c) => c.textContent);
    if (!shown.includes(s.vars_label)) throw new Error("step " + (i + 1) + " hides its vars_label " + s.vars_label);
    out.push("vars " + (i + 1) + " " + s.vars_label);
  }
  const firstBtn = rowsOf().map((r) => r.children[0]).find((g) => g.onclick);
  if (firstBtn) firstBtn.onclick();
  const deeper = deeperOf();
  if (!deeper) throw new Error("no Explain deeper button on step " + (i + 1));
  deeper.onclick();
  const at = s.file + ":" + (s.focus.length ? s.focus[0] : s.start);
  if (prompts[prompts.length - 1] !== "walk: go deeper on step " + (i + 1) + " (" + at + ")") {
    throw new Error("bad deeper prompt " + prompts[prompts.length - 1]);
  }
  key("ArrowRight");
}
if (live) {
  if (n !== 1 || !Number.isInteger(spec.stop)) throw new Error("live card without one step and a stop");
  if (part("pos") || root.listeners.keydown) throw new Error("live card carries tour navigation");
  const s = spec.steps[0];
  const header = part("file").textContent;
  if (header !== "Stop " + spec.stop + " · " + s.file + ":" + (s.focus.length ? s.focus[0] : s.start)) {
    throw new Error("bad live header " + header);
  }
  out.unshift("header " + header);
  const ctl = part("ctl").children;
  ctl.forEach((b) => b.onclick());
  const want = ["step over", "step into", "step out", "continue", "stop"].map((c) => "debug-walk: " + c + " (stop " + spec.stop + ")");
  if (JSON.stringify(prompts.slice(-5)) !== JSON.stringify(want)) throw new Error("bad live prompts " + prompts.slice(-5));
  if (ctl.map((b) => b.textContent).join("|") !== "Step over ↗|Step into ↗|Step out ↗|Continue ↗|Stop ↗") {
    throw new Error("bad live labels");
  }
  const apart = (b) => /margin-left:auto/.test(b.style.cssText || "");
  if (!apart(ctl[4]) || ctl.slice(0, 4).some(apart)) throw new Error("Stop is not set apart");
} else {
  const pos = part("pos").textContent;
  if (pos !== "Step 1/" + n) throw new Error("wrap-around failed: " + pos);
  const hidden = ["prev", "next", "pos"].filter((x) => part(x).style.display === "none").length;
  if (hidden !== (n === 1 ? 3 : 0)) throw new Error("one-step tour chrome: " + hidden + " of prev/next/pos hidden for " + n + " steps");
  if ((n === 1) !== /one step/.test(part("head").textContent)) throw new Error("heading ignores the step count");
}
const ok = /^(walk: explain .+:[0-9]+ \(step [0-9]+\)|walk: go deeper on step [0-9]+ \(.+:[0-9]+\)|debug-walk: (step over|step into|step out|continue|stop) \(stop [0-9]+\))$/;
const bad = prompts.find((p) => !ok.test(p));
if (bad !== undefined) throw new Error("bad prompt " + bad);
console.log("OK", n, rows.join(","));
if (showAll) {
  out.concat(prompts.map((p) => "prompt " + p)).forEach((l) => console.log(l));
  if (live) console.log("stop button set apart");
}
