import hashlib, json, sys, pathlib

TEMPLATE = r"""<div id="walk-WID" tabindex="0" style="outline:none;padding:0.5rem 0">
<h2 class="sr-only">Code walkthrough: TITLE, NSTEPS steps. Use Prev and Next or the arrow keys.</h2>
<div style="display:flex;align-items:center;gap:8px;margin:0 0 8px">
<button id="walk-prev-WID" aria-label="Previous step"><i class="ti ti-arrow-left" aria-hidden="true"></i> Prev</button>
<button id="walk-next-WID" aria-label="Next step">Next <i class="ti ti-arrow-right" aria-hidden="true"></i></button>
<span id="walk-pos-WID" style="font-size:13px;color:var(--text-secondary,#666)"></span>
<span id="walk-file-WID" style="font-size:13px;color:var(--text-secondary,#666);font-family:var(--font-mono,ui-monospace,Menlo,monospace);margin-left:auto"></span>
</div>
<div id="walk-code-WID" style="border:0.5px solid var(--border,#ddd);border-radius:var(--radius,8px);overflow-x:auto;padding:6px 0;font-family:var(--font-mono,ui-monospace,Menlo,monospace);font-size:13px;line-height:20px;background:var(--surface-1,#fff)"></div>
<p id="walk-cap-WID" style="font-size:14px;line-height:1.6;color:var(--text-primary,#222);margin:10px 0 8px"></p>
<div id="walk-jumps-WID" style="display:flex;flex-wrap:wrap;gap:8px"></div>
<p id="walk-note-WID" style="font-size:12px;color:var(--text-muted,#888);margin:6px 0 0"></p>
<script type="text/plain" id="walk-data-WID">DATA</script>
<script>
(function () {
  var W = "WID";
  var root = document.getElementById("walk-" + W);
  var NL = String.fromCharCode(10);
  var b64 = document.getElementById("walk-data-" + W).textContent.trim();
  var data = JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(b64), function (ch) { return ch.charCodeAt(0); })));
  var el = function (n) { return document.getElementById("walk-" + n + "-" + W); };
  var k = 0, n = data.steps.length;
  var maxRows = Math.max.apply(null, data.steps.map(function (s) { return s.code.split(NL).length; }));
  el("code").style.minHeight = (maxRows * 20 + 12) + "px";
  function ask(text) {
    if (typeof sendPrompt === "function") { sendPrompt(text); return; }
    if (navigator.clipboard) { navigator.clipboard.writeText(text); }
    el("note").textContent = "Copied, paste to ask";
  }
  function render() {
    var s = data.steps[k];
    el("pos").textContent = "Step " + (k + 1) + "/" + n;
    el("file").textContent = s.file + ":" + s.start + "–" + s.end;
    var panel = el("code");
    panel.replaceChildren();
    s.code.split(NL).forEach(function (text, i) {
      var line = s.start + i;
      var row = document.createElement("div");
      row.style.cssText = "display:flex;white-space:pre;min-width:max-content;padding:0 12px 0 0";
      if (s.focus.indexOf(line) >= 0) { row.style.background = "var(--bg-warning,#fdf3d6)"; }
      var g = document.createElement("button");
      g.textContent = String(line);
      g.setAttribute("aria-label", "Explain line " + line);
      g.title = "Explain this line";
      g.style.cssText = "all:unset;cursor:pointer;width:4ch;text-align:right;padding:0 12px 0 8px;color:var(--text-muted,#999);user-select:none;flex:none";
      g.onclick = function () { ask("walk: explain " + s.file + ":" + line + " (step " + (k + 1) + ")"); };
      var c = document.createElement("span");
      c.textContent = text;
      row.appendChild(g); row.appendChild(c);
      panel.appendChild(row);
    });
    el("cap").textContent = s.caption;
    var j = el("jumps");
    j.replaceChildren();
    var deeper = document.createElement("button");
    deeper.textContent = "Explain deeper ↗";
    deeper.onclick = function () { ask("walk: go deeper on step " + (k + 1)); };
    j.appendChild(deeper);
    (s.jumps || []).forEach(function (jp) {
      var b = document.createElement("button");
      b.textContent = jp.label + " ↗";
      b.onclick = function () { ask(jp.prompt); };
      j.appendChild(b);
    });
  }
  function go(d) { k = (k + d + n) % n; render(); }
  el("prev").onclick = function () { go(-1); };
  el("next").onclick = function () { go(1); };
  root.addEventListener("keydown", function (e) {
    if (e.key === "ArrowLeft") { go(-1); e.preventDefault(); }
    if (e.key === "ArrowRight") { go(1); e.preventDefault(); }
  });
  render();
})();
</script>
</div>"""


def build(spec):
    raw = json.dumps(spec, sort_keys=True, ensure_ascii=False)
    wid = "w" + hashlib.sha1(raw.encode()).hexdigest()[:8]
    import base64
    data = base64.b64encode(json.dumps(spec, ensure_ascii=False).encode("utf-8")).decode("ascii")
    out = (TEMPLATE.replace("WID", wid).replace("TITLE", spec["title"])
            .replace("NSTEPS", str(len(spec["steps"]))).replace("DATA", data))
    assert chr(92) not in out, "backslash in fragment"
    return out


CART = """class Cart:
    def __init__(self):
        self.items = []

    def add(self, sku, qty, unit_price):"""

HOSTILE = "\n".join([
    "html = \"</script><b>bold</b>\"",
    "/* c */ <!-- c -->",
    "tpl = `hello ${x}`",
    "\tindented with a tab",
    "caf\u00e9 \u2028 after a line separator",
    "long = \"" + ("x" * 290) + "\"",
    "end",
])

PRICING = "\n".join(
    ["def apply_discount(price, qty):"]
    + ["    # rule %d" % i for i in range(1, 21)]
    + ["    if qty >= 10:", "        price *= 0.9", "    price *= 0.9 if qty >= 10 else 1"]
)

spike = {"title": "spike", "mode": "walk", "steps": [
    {"file": "cart.py", "start": 1, "end": 5, "focus": [5], "caption": "Short step: the cart keeps a list of items. Prev/Next should not move between this 5-row step and the 24-row step 3.", "jumps": [{"label": "Jump into add", "prompt": "walk: jump into Cart.add"}]},
    {"file": "hostile.txt", "start": 1, "end": 7, "focus": [1, 2], "caption": "Hostile content. Every line must show exactly as written, including the closing script tag, the bold tag as text, comments, a backtick template, a tab, an accented e, a line separator, and a 300-character line that scrolls sideways."},
    {"file": "pricing.py", "start": 10, "end": 33, "focus": [31, 32, 33], "caption": "Tall step, 24 rows. The planted bug: the 10 percent discount is applied twice for 10 or more items."},
]}

full = {"title": "spike full size", "mode": "walk", "steps": [
    {"file": "pricing.py", "start": 10, "end": 33, "focus": [31 - (i % 3)], "caption": "Full-size step %d of 12, 24 rows each, for the time-to-interactive check." % (i + 1)}
    for i in range(12)
]}

for s in spike["steps"]:
    s["code"] = {"cart.py": CART, "hostile.txt": HOSTILE, "pricing.py": PRICING}[s["file"]]
for s in full["steps"]:
    s["code"] = PRICING

out_spike, out_full = sys.argv[1], sys.argv[2]
pathlib.Path(out_spike).write_text(build(spike))
pathlib.Path(out_full).write_text(build(full))
for p in (out_spike, out_full):
    t = pathlib.Path(p).read_text()
    print(p, len(t.encode()), "bytes", "comments" if ("<!--" in t.split("walk-data")[0] or "/*" in t.split("walk-data")[0]) else "clean")
