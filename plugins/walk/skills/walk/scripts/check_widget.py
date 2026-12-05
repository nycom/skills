"""Lint a /walk:walk stepper fragment or saved .html.

Exit 0 prints "OK <n> steps"; exit 1 prints one "FAIL <rule>: <detail>" line per
problem on stdout. Rules:
  missing       the file cannot be read
  backslash     the page contains a backslash
  markup        no walk-data block, banned markup outside it, or data that does not decode
  checksum      data-sum is absent or is not the FNV-1a hash of the base64 text
  cap_size      fragment over 28000 bytes (one trailing newline not counted)
  cap_steps     more than 12 steps
  cap_lines     a step over 24 rows
  cap_caption   a caption over 280 characters
  malformed     the data or a step is not the shape the builder writes (mode other
                than walk/trace, a vars state outside the mapping; a live card's
                stop that is not an integer >= 1 on a one-step trace, a live card
                with jumps, or a page template that does not match stop), or holds
                NaN/Infinity (browser JSON.parse rejects them)
  return_var    a "(return) ..." pseudo-variable is shown
  secret        a secret-bearing file (by name, or with --root a private-key block
                in it) or a private-key block in the rows shows code instead of the
                skipped row
  secret_value  a vars before/after value the builder would hide (sensitive name,
                credential keyword or shape) that is not a <redacted:...>
                placeholder, or a credential shape in agent text (title and the
                h2, note, caption, vars_label, stack, jumps)
  focus         a focus line outside start..end
  lines         row count differs from the line-number count, or the rows do not
                cover start..end
  nums          line numbers do not rise by one within start..end, or an elision
                marker's count is not the gap it stands for
  drift         (--root only) a shown row differs from the file's line
Base64 may be wrapped; whitespace (code <= 32, as the widget's script does) is ignored.
"""
import argparse
import sys
sys.dont_write_bytecode = True  # keep __pycache__ out of the plugin tree
import base64
import html
import importlib.util
import json
import pathlib
import re
import sys

_spec = importlib.util.spec_from_file_location("walk_build_stepper", pathlib.Path(__file__).resolve().parent / "build_stepper.py")
bs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bs)

MAX_STEPS, MAX_ROWS, MAX_CAPTION, MAX_BYTES = bs.MAX_STEPS, bs.MAX_ROWS, bs.MAX_CAPTION, bs.MAX_BYTES
SKIPPED = bs.SKIPPED
DATA_RE = re.compile(r'<script type="text/plain" id="walk-data-w[0-9a-f]+"(?: data-sum="([0-9a-f]*)")?>([^<]*)</script>')
MARKER_RE = re.compile(re.escape(bs.MARKER).replace("%d", "([0-9]+)"))
BANNED = ["<!--", "/*", "position: fixed", "position:fixed", "<html", "<head", "<body"]
H2_RE = re.compile(r"<h2[^>]*>([^<]*)</h2>")


class NonFinite(ValueError):
    pass


def _reject_constant(name):
    raise NonFinite(name)


def check_step(i, s, root):
    fails = []
    if not isinstance(s, dict):
        raise TypeError("not an object")
    rows = s["code"].split("\n")
    start, end = s["start"], s["end"]
    if len(rows) > MAX_ROWS:
        fails.append("cap_lines: step %d has %d > %d" % (i, len(rows), MAX_ROWS))
    if len(s.get("caption", "")) > MAX_CAPTION:
        fails.append("cap_caption: step %d caption %d > %d" % (i, len(s["caption"]), MAX_CAPTION))
    vars_ = s.get("vars") or []
    if any(v.get("state") not in bs.STATES for v in vars_):
        fails.append("malformed: step %d vars state outside %s" % (i, ", ".join(map(str, bs.STATES))))
    if any(bs.is_return_var(v.get("name", "")) for v in vars_):
        fails.append("return_var: step %d shows a (return) pseudo-variable" % i)
    leaks = [v.get("name") for v in vars_ if any(bs.redact_value(str(v.get("name")), v.get(k)) != v.get(k)
                                                 for k in ("before", "after"))]
    leaks += ["stack[%d]" % j for j, f in enumerate(s.get("stack") or []) if bs.has_shape(f)]
    leaks += [k for k in ("caption", "vars_label") if bs.has_shape(s.get(k))]
    leaks += ["jumps[%d]" % j for j, jp in enumerate(s.get("jumps") or [])
              if bs.has_shape(jp.get("label")) or bs.has_shape(jp.get("prompt"))]
    if leaks:
        fails.append("secret_value: step %d %s hold a credential-shaped value" % (i, ", ".join(map(str, leaks))))
    bad = [f for f in s.get("focus", []) if not start <= f <= end]
    if bad:
        fails.append("focus: step %d focus %s outside %d..%d" % (i, bad, start, end))
    if s["code"] == SKIPPED:
        return fails
    path = pathlib.Path(root) / s["file"] if root else None
    if (bs.secret_path(s["file"], root) or bs.PRIVATE_KEY_RE.search(s["code"])
            or (path and path.is_file() and bs.has_private_key(path))):
        fails.append("secret: step %d %s is secret-bearing but shows code" % (i, s["file"]))
    nums = s.get("nums") or list(range(start, end + 1))
    if len(nums) != len(rows):
        fails.append("lines: step %d has %d rows for %d line numbers" % (i, len(rows), len(nums)))
        return fails
    line = start
    for n, row in zip(nums, rows):
        if n is None:
            m = MARKER_RE.fullmatch(row)
            if not m:
                fails.append("nums: step %d row %r has no line number and is not a %r marker" % (i, row[:40], bs.MARKER))
                break
            line += int(m.group(1))
        elif n != line:
            fails.append("nums: step %d line %s where %d expected (numbers rise by one within %d..%d)" % (i, n, line, start, end))
            break
        else:
            line += 1
    else:
        if line != end + 1:
            fails.append("lines: step %d rows cover %d..%d, not %d..%d" % (i, start, line - 1, start, end))
    if root and not any(f.startswith("nums:") for f in fails):
        disk = bs.read_lines(path) if path.is_file() else []
        for n, row in zip(nums, rows):
            if n is not None and (n > len(disk) or disk[n - 1] != row):
                fails.append("drift: step %d %s:%d differs from disk" % (i, s["file"], n))
                break
    return fails


def check(text, root=None):
    fails = []
    frag = text[text.find('<div id="walk-'):] if text.lstrip().lower().startswith("<!doctype") else text
    if frag.endswith("\n"):
        frag = frag[:-1]
    if chr(92) in text:
        fails.append("backslash: fragment contains a backslash")
    m = DATA_RE.search(frag)
    if not m:
        return fails + ["markup: no walk-data block"], 0
    outside = frag[:m.start()] + frag[m.end():]
    for b in BANNED:
        if b in outside:
            fails.append("markup: %r outside the data block" % b)
    size = len(frag.encode("utf-8"))
    if size > MAX_BYTES:
        fails.append("cap_size: %d > %d bytes" % (size, MAX_BYTES))
    h2 = H2_RE.search(outside)
    if h2 and bs.has_shape(html.unescape(h2.group(1))):
        fails.append("secret_value: title in the h2 holds a credential-shaped value")
    b64 = "".join(c for c in m.group(2) if ord(c) > 32)
    if not b64.isascii():
        return fails + ["checksum: data block has non-ASCII characters (damaged in transport)"], 0
    if m.group(1) is None:
        fails.append("checksum: data block has no data-sum")
    elif bs.fnv1a(b64) != m.group(1):
        fails.append("checksum: data-sum %s, data hashes to %s (damaged in transport)" % (m.group(1), bs.fnv1a(b64)))
    try:
        data = json.loads(base64.b64decode(b64, validate=True).decode("utf-8"), parse_constant=_reject_constant)
    except NonFinite as e:
        return fails + ["malformed: data holds %s, which the widget cannot parse" % e], 0
    except (ValueError, RecursionError) as e:
        return fails + ["markup: data block does not decode (%s)" % e], 0
    if not isinstance(data, dict) or not isinstance(data.get("steps"), list):
        return fails + ["malformed: data is not an object with a steps list"], 0
    steps = data["steps"]
    if data.get("mode", "walk") not in bs.MODES:
        fails.append("malformed: mode is not walk or trace")
    for k in ("note", "title"):
        if bs.has_shape(data.get(k)):
            fails.append("secret_value: %s holds a credential-shaped value" % k)
    if len(steps) > MAX_STEPS:
        fails.append("cap_steps: %d > %d" % (len(steps), MAX_STEPS))
    live = "stop" in data
    if live:
        st = data["stop"]
        if not (isinstance(st, int) and not isinstance(st, bool) and st >= 1) or data.get("mode") != "trace" or len(steps) != 1:
            fails.append("malformed: stop is not an integer >= 1 on a one-step trace")
        elif isinstance(steps[0], dict) and "jumps" in steps[0]:
            fails.append("malformed: a live card (stop) carries jumps; its template writes the step buttons")
    if live != ('id="walk-ctl-' in outside):
        fails.append("malformed: the page template does not match the data (the live template goes with stop)")
    for i, s in enumerate(steps, 1):
        try:
            fails += check_step(i, s, root)
        except Exception as e:  # any shape error in one step is a lint finding, not a crash
            fails.append("malformed: step %d %s: %s" % (i, type(e).__name__, e))
    return fails, len(steps)


def main(argv=None):
    for stream in (sys.stdin, sys.stdout, sys.stderr):  # a Windows console or redirect defaults to cp1252
        if hasattr(stream, "reconfigure"):  # output keeps a lenient handler: a non-UTF-8 path still prints
            stream.reconfigure(encoding="utf-8", **({} if stream is sys.stdin else {"errors": "backslashreplace"}))
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("file")
    ap.add_argument("--root", help="compare each step's code with the files under this directory")
    a = ap.parse_args(argv)
    try:
        text = pathlib.Path(a.file).read_text(encoding="utf-8")
    except (OSError, ValueError) as e:
        print("FAIL missing: cannot read %s (%s)" % (a.file, getattr(e, "strerror", None) or e))
        return 1
    fails, n = check(text, a.root)
    for f in fails:
        print("FAIL " + f)
    if not fails:
        print("OK %d steps" % n)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
