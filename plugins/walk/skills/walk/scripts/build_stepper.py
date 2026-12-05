"""Build a /walk:walk stepper widget fragment from a step spec.

Reads every code range from disk, skips secret-bearing files (name, symlink target, private-key block), hides a vars
value whole when its name is sensitive or it holds a credential keyword or shape, replaces credential shapes in place
in agent text, and emits a backslash-free HTML fragment whose data travels as base64 with an FNV-1a checksum.
--markdown prints the no-widget fallback from the same scrubbed data instead. Unknown spec keys are errors.
A spec with "stop" (a one-step trace) is a /walk:debug-walk live card: the slim live template, which writes its five
step buttons from the stop number; live_jumps(stop) is the same list, for --markdown and the tests.
Exit 0: fragment (or markdown) on stdout. Exit 1: ERROR on stderr. Exit 2: SPLIT on stderr, split as the line says.
"""
import argparse
import base64
import hashlib
import html
import json
import math
import os
import pathlib
import re
import sys

MAX_STEPS, MAX_ROWS, MAX_CAPTION, MAX_BYTES, MAX_JUMPS = 12, 24, 280, 28000, 5
SKIPPED = "(skipped: secret-bearing file)"
REDACTED = "<redacted:by-walk>"
TOP_KEYS = ("title", "mode", "note", "stop", "steps")
STEP_KEYS = ("file", "start", "end", "focus", "elide", "caption", "jumps", "vars", "vars_label", "stack")
B64_WIDTH = 76
SAVE_HEAD = ('<!doctype html><meta charset="utf-8"><title>walk</title>'
             '<style>body{font-family:system-ui,sans-serif;max-width:760px;margin:2rem auto;padding:0 1rem}'
             '.sr-only{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}</style>')

# Secret-bearing file names, tested against every path component.
SECRET_NAMES = (".netrc", "_netrc", ".npmrc", ".pgpass", ".pypirc", ".htpasswd", ".git-credentials", "kubeconfig",
                ".s3cfg", ".boto", ".my.cnf", ".dockercfg")
SECRET_PREFIXES = (".env", "id_rsa", "id_dsa", "id_ed25519", "id_ecdsa")
SECRET_INFIXES = (".env.",)
SECRET_SUFFIXES = (".env", ".pem", ".key", ".p12", ".pfx", ".jks", ".keystore", ".ppk", ".p8",
                   ".tfvars", ".tfstate", ".tfstate.backup")
SECRET_WORDS = ("secret", "credential", "token", "password", "passwd", "apikey", "api_key", "api-key",
                "service-account", "service_account")
# (folder, file) pairs that are secret-bearing only together.
SECRET_PAIRS = ((".docker", "config.json"), (".git", "config"), (".kube", "config"))
PRIVATE_KEY_RE = re.compile(r"-----BEGIN[A-Z ]*PRIVATE KEY(?: BLOCK)?-----")

# Credential shapes. These live in Python only, never in the fragment.
_NOT_ALNUM = r"(?<![A-Za-z0-9])"
_HAS_DIGIT = re.compile(r"[0-9]")
SECRET_VALUE_RES = (  # (pattern, predicate the match must pass or None)
    (re.compile(r"-----BEGIN[A-Z ]*PRIVATE KEY(?: BLOCK)?-----(?:.*?-----END[A-Z ]*PRIVATE KEY(?: BLOCK)?-----|.*)", re.S), None),
    (re.compile(_NOT_ALNUM + r"[sr]k[-_][A-Za-z0-9_-]{8,}"), _HAS_DIGIT.search),
    (re.compile(_NOT_ALNUM + r"gh[pousr]_[A-Za-z0-9]{16,}"), None),
    (re.compile(_NOT_ALNUM + r"github_pat_[A-Za-z0-9_]{16,}"), None),
    (re.compile(r"A[KS]IA[0-9A-Z]{16}"), None),
    (re.compile(_NOT_ALNUM + r"xox[abpr]-[A-Za-z0-9-]{8,}"), None),
    (re.compile(_NOT_ALNUM + r"xapp-[A-Za-z0-9-]{8,}"), None),
    (re.compile(_NOT_ALNUM + r"glpat-[A-Za-z0-9_-]{16,}"), None),
    (re.compile(_NOT_ALNUM + r"npm_[A-Za-z0-9]{30,}"), None),
    (re.compile(_NOT_ALNUM + r"AIza[A-Za-z0-9_-]{30,}"), None),
    (re.compile(_NOT_ALNUM + r"eyJ[A-Za-z0-9_-]{4,}[.][A-Za-z0-9_-]{4,}[.][A-Za-z0-9_-]{4,}"), None),
)
# Agent text: a PEM header through its END line, else the header plus base64 lines below it, never the prose after it.
TEXT_PEM_RE = re.compile(r"-----BEGIN[A-Z ]*PRIVATE KEY(?: BLOCK)?-----(?:.*?-----END[A-Z ]*PRIVATE KEY(?: BLOCK)?-----|(?:[ \t]*\r?\n[A-Za-z0-9+/=]{16,})*)", re.S)
TEMPLATE_SLOT_RE = re.compile(r"[{$%<*].*|[*x]+")  # {password}, ${DB_PASS}, %s, <pass>, ***: placeholders, not credentials
# URL userinfo scheme://user:password@host: keeps group 1, redacts group 2 (may hold '@'; the host may not).
USERINFO_RE = re.compile(r"""(://[^/\s:@'"]*:)([^\s'"/]+)(?=@[^@\s'"/]*(?:[/\s'"]|$))""")
# Debugger values only: a password cut off before '@', and user:pass@host without a scheme (prose: npm:react@18.2.0).
VALUE_ONLY_RES = (
    re.compile(r"""://[^/\s:@'"]*:(?![0-9]+(?:[.]{3}|…)?['"]?$|<redacted:)[^@\s'"/]+?(?:[.]{3}|…)?['"]?$"""),
    re.compile(r"""(?<![\w/:@.<])(?!mailto:)[\w.%+-]{0,64}:(?!<redacted:)[^@\s'"/:<>]{1,256}@[\w.-]"""),
)
PLACEHOLDER_RE = re.compile(r"<redacted:[a-z0-9-]+>")
MODES = ("walk", "trace")
STATES = ("changed", "new", "unknown_new", "gone", "local", None)
# A debugger value holding one of these (any case) is hidden whole.
SECRET_KEYWORDS = ("password", "passwd", "passphrase", "secret", "token", "apikey", "api_key", "api-key", "authorization",
                   "bearer", "credential", "private key", "private_key", "privatekey", "private-key", "cookie", "session_id",
                   "sessionid", "session-id", "client_secret", "access_key", "accesskey", "access-key", "api key",
                   "pass_phrase")
# Variable names that name a credential: see sensitive_key().
_KEY_WORD_RE = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[0-9]+")
KEY_ANYWHERE = ("password", "passwd", "passphrase", "secret", "credential", "databaseurl")
KEY_WORDS = {"token", "tokens", "key", "keys", "apikey", "auth", "authorization", "creds", "dsn", "cookie",
             "cookies", "session", "sessionid", "sid", "refresh"}
KEY_WORD_ENDS = ("token", "tokens", "apikey", "accesskey", "privatekey", "authkey", "sessionid")
KEY_LAST_WORDS = {"pass", "pw", "pwd"}
LINE_BREAK_RE = re.compile(r"\r\n|\r|\n")
MARKER = "… %d lines …"

TEMPLATE = (pathlib.Path(__file__).resolve().parent / "stepper_template.html").read_text(encoding="utf-8")
LIVE_TEMPLATE = (pathlib.Path(__file__).resolve().parent / "stepper_live.html").read_text(encoding="utf-8")
SLOTS = re.compile("WID|TITLE|DATA|NSTEPS|CHECKSUM|STOPNUM")
LIVE_BUTTONS = (("Step over", "step over"), ("Step into", "step into"), ("Step out", "step out"),
                ("Continue", "continue"), ("Stop", "stop"))


class JsonFloat(float):
    """A JSON number with a fraction or exponent that keeps the literal the spec wrote (1E5, not 100000.0)."""
    def __new__(cls, literal):
        num = super().__new__(cls, literal)
        num.literal = literal
        return num


class SpecError(Exception):
    pass


class Split(Exception):
    pass


def is_secret(name):
    """True when one path component names a secret-bearing file or folder."""
    n = name.lower()
    return (n in SECRET_NAMES or n.startswith(SECRET_PREFIXES) or n.endswith(SECRET_SUFFIXES)
            or any(w in n for w in SECRET_INFIXES + SECRET_WORDS))


def secret_parts(parts):
    """True when a component, or a (folder, file) pair of adjacent components, is secret-bearing."""
    low = [p.lower() for p in parts]
    return any(is_secret(p) for p in parts) or any(pair in SECRET_PAIRS for pair in zip(low, low[1:]))


def has_private_key(path):
    """True when the file holds a private-key block (PEM, PGP)."""
    try:
        return bool(PRIVATE_KEY_RE.search(path.read_bytes().decode("utf-8", errors="replace")))
    except OSError:
        return False


def _link_parts(path, limit=40):
    seqs = []
    for _ in range(limit):
        if not path.is_symlink():
            break
        target = pathlib.Path(os.readlink(path))
        seqs.append(list(target.parts))
        path = path.parent / target
    return seqs


def secret_path(file, root=None):
    """True when any component of file, of its symlink targets, or of its resolved path under root is secret-bearing."""
    seqs = [list(pathlib.PurePath(file).parts)]
    if root is not None:
        root = pathlib.Path(root).resolve()
        resolved = (root / file).resolve()
        seqs += _link_parts(root / file)
        try:
            seqs.append(list(resolved.relative_to(root).parts))
        except ValueError:
            seqs.append(list(resolved.parts[-2:]))
    return any(secret_parts(s) for s in seqs)


def sensitive_key(key):
    """True when a variable, dict key, kwarg or env name names a credential: dbPassword, X-Api-Key, db.password, pw."""
    words = [w.lower() for w in _KEY_WORD_RE.findall(key)]
    joined = "".join(words)
    return bool(words) and (any(k in joined for k in KEY_ANYWHERE) or any(w in KEY_WORDS for w in words)
                            or any(w.endswith(KEY_WORD_ENDS) for w in words) or words[-1] in KEY_LAST_WORDS)


def scrub_text(text):
    """Agent-written text: replace each credential shape in place with REDACTED; prose and key=value pass through."""
    if not isinstance(text, str):
        return text
    for _ in range(4):  # a replacement can expose a shape its neighbour hid (AKIA…rk_live…): repeat until stable
        new = text
        new = TEXT_PEM_RE.sub(REDACTED, new)
        for rx, keep_unless in SECRET_VALUE_RES[1:]:
            new = rx.sub(lambda m: REDACTED if keep_unless is None or keep_unless(m.group(0)) else m.group(0), new)
        new = USERINFO_RE.sub(lambda m: m.group(0) if TEMPLATE_SLOT_RE.fullmatch(m.group(2)) else m.group(1) + REDACTED, new)
        if new == text:
            break
        text = new
    return text


def has_shape(text):
    return isinstance(text, str) and scrub_text(text) != text


def redact_value(name, value):
    """A debugger value, or REDACTED in its place when the name is sensitive or the value holds a keyword or a shape.
    None, a whole <redacted:…> placeholder and values of 4 characters or fewer pass through."""
    text = "" if value is None else str(value)
    if len(text) <= 4 or PLACEHOLDER_RE.fullmatch(text):
        return value
    if (sensitive_key(name) or any(k in text.lower() for k in SECRET_KEYWORDS) or has_shape(text)
            or any(rx.search(text) for rx in VALUE_ONLY_RES)):
        return REDACTED
    return value


def is_return_var(name):
    return str(name).strip().startswith("(return)")


def live_jumps(stop):
    """The live card's buttons: each prompt names the stop it was rendered at, so a click on an older card shows as stale."""
    return [{"label": label, "prompt": "debug-walk: %s (stop %d)" % (cmd, stop)} for label, cmd in LIVE_BUTTONS]


def fnv1a(text):
    """FNV-1a 32-bit hash of an ASCII string, as 8 hex digits."""
    h = 0x811C9DC5
    for b in text.encode("ascii"):
        h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return "%08x" % h


def read_lines(path):
    # Number lines as Python and the debugger do: CRLF, a lone CR and LF each end a line.
    # Not str.splitlines(), which also splits on U+2028 and friends.
    lines = LINE_BREAK_RE.split(path.read_bytes().decode("utf-8", errors="replace"))
    return lines[:-1] if len(lines) > 1 and lines[-1] == "" else lines


def need(ok, msg):
    if not ok:
        raise SpecError(msg)


def as_int(v, what):
    if isinstance(v, int) and not isinstance(v, bool):
        return v
    if isinstance(v, float) and v.is_integer():
        return int(v)
    if isinstance(v, str):
        try:
            return int(v.strip())
        except ValueError:
            pass
    raise SpecError("%s must be an integer, got %r" % (what, v))


def is_scalar(v):
    """JSON scalar the browser can parse: NaN and Infinity are not."""
    return v is None or isinstance(v, (str, int, bool)) or (isinstance(v, float) and math.isfinite(v))


def clean_vars(i, raw):
    need(isinstance(raw, list), "step %d: vars must be a list" % i)
    out = []
    for v in raw:
        need(isinstance(v, dict) and isinstance(v.get("name"), str),
             "step %d: vars entries must be objects with a string name" % i)
        need(set(v) <= {"name", "before", "after", "state"}, "step %d: vars entry keys are name, before, after, state" % i)
        need(all(is_scalar(v.get(k)) for k in ("before", "after")),
             "step %d: vars before/after must be strings, finite numbers or null" % i)
        need(v.get("state") in STATES, "step %d: vars state must be one of %s" % (i, ", ".join(map(str, STATES))))
        if is_return_var(v["name"]):  # a call's return value can hold what was redacted under its variable's name
            continue
        # The debugger's text, not a JSON number the browser would reformat (2**64, 90.0, -0.0).
        text = {k: None if v.get(k) is None else str(getattr(v[k], "literal", v[k])) for k in ("before", "after")}
        out.append({"name": v["name"], "before": redact_value(v["name"], text["before"]),
                    "after": redact_value(v["name"], text["after"]), "state": v.get("state")})
    return out


def check_step_fields(i, step):
    need(isinstance(step, dict), "step %d: must be an object" % i)
    extra = sorted(set(step) - set(STEP_KEYS))
    need(not extra, "step %d: unknown key(s) %s; allowed: %s" % (i, ", ".join(extra), ", ".join(STEP_KEYS)))
    for key in ("file", "start", "end", "caption"):
        need(key in step, "step %d: missing %s" % (i, key))
    need(isinstance(step["file"], str) and step["file"], "step %d: file must be a non-empty string" % i)
    need(isinstance(step["caption"], str), "step %d: caption must be a string" % i)
    need(isinstance(step.get("focus", []), list), "step %d: focus must be a list" % i)
    need(isinstance(step.get("elide", []), list) and all(isinstance(p, list) and len(p) == 2 for p in step.get("elide", [])),
         "step %d: elide must be a list of [a, b] pairs" % i)
    need(isinstance(step.get("vars_label", ""), str), "step %d: vars_label must be a string" % i)
    need(isinstance(step.get("stack", []), list) and all(isinstance(f, str) for f in step.get("stack", [])),
         "step %d: stack must be a list of strings" % i)
    jumps = step.get("jumps", [])
    need(isinstance(jumps, list) and all(isinstance(j, dict) and set(j) == {"label", "prompt"}
                                         and all(isinstance(x, str) for x in j.values()) for j in jumps),
         "step %d: jumps must be a list of {label, prompt} strings" % i)
    need(len(jumps) <= MAX_JUMPS, "step %d: %d jumps > %d" % (i, len(jumps), MAX_JUMPS))


def build_step(i, step, root):
    check_step_fields(i, step)
    path = (root / step["file"]).resolve()
    if root != path and root not in path.parents:
        raise SpecError("step %d: %s is outside root" % (i, step["file"]))
    start, end = as_int(step["start"], "step %d: start" % i), as_int(step["end"], "step %d: end" % i)
    if start < 1 or end < start:
        raise SpecError("step %d: bad range %d..%d" % (i, start, end))
    out = {"file": step["file"], "start": start, "end": end, "caption": scrub_text(step["caption"]),
           "focus": [as_int(f, "step %d: focus" % i) for f in step.get("focus", [])]}
    if "jumps" in step:
        out["jumps"] = [{"label": scrub_text(j["label"]), "prompt": scrub_text(j["prompt"])} for j in step["jumps"]]
    if "vars" in step:
        out["vars"] = clean_vars(i, step["vars"])
    if "vars_label" in step:
        out["vars_label"] = scrub_text(step["vars_label"])
    if "stack" in step:
        out["stack"] = [scrub_text(f) for f in step["stack"]]
    if len(out["caption"]) > MAX_CAPTION:
        raise Split("step %d caption %d > %d characters, shorten it" % (i, len(out["caption"]), MAX_CAPTION))
    secret, link = secret_path(step["file"], root), root / step["file"]
    if through_missing_dir(root, step["file"]) or (not link.is_file() and not (secret and link.is_symlink())):
        raise SpecError("step %d: %s not found" % (i, step["file"]))
    if secret or has_private_key(path):  # a dangling secret symlink (.env -> absent .env.local) is skipped too
        out.update(code=SKIPPED, nums=[None], focus=[])
        return out
    lines = read_lines(path)
    if end > len(lines):
        raise SpecError("step %d: %s has %d lines, range ends at %d" % (i, step["file"], len(lines), end))
    bad = [f for f in out["focus"] if not start <= f <= end]
    if bad:
        raise SpecError("step %d: focus %s outside %d..%d" % (i, bad, start, end))
    elide = sorted((as_int(a, "step %d: elide" % i), as_int(b, "step %d: elide" % i)) for a, b in step.get("elide", []))
    for a, b in elide:
        if not start <= a <= b <= end:
            raise SpecError("step %d: elide %d..%d outside %d..%d" % (i, a, b, start, end))
        hidden = [f for f in out["focus"] if a <= f <= b]
        if hidden:
            raise SpecError("step %d: focus %s inside elided %d..%d" % (i, hidden, a, b))
    for (a1, b1), (a2, b2) in zip(elide, elide[1:]):
        if a2 <= b1:
            raise SpecError("step %d: elide %d..%d and %d..%d overlap" % (i, a1, b1, a2, b2))
    rows, nums, ln = [], [], start
    starts = dict(elide)
    while ln <= end:
        if ln in starts:
            rows.append(MARKER % (starts[ln] - ln + 1)); nums.append(None); ln = starts[ln] + 1
        else:
            rows.append(lines[ln - 1]); nums.append(ln); ln += 1
    if len(rows) > MAX_ROWS:
        raise Split("step %d has %d rows > %d, split it or elide lines" % (i, len(rows), MAX_ROWS))
    out["code"] = "\n".join(rows)
    out["nums"] = nums
    return out


def build_data(spec, root):
    """Validated, scrubbed step data: what the fragment carries and --markdown prints."""
    need(isinstance(spec, dict), "spec must be a JSON object")
    extra = sorted(set(spec) - set(TOP_KEYS))
    need(not extra, "unknown spec key(s) %s; allowed: %s" % (", ".join(extra), ", ".join(TOP_KEYS)))
    for key in ("title", "note"):
        need(isinstance(spec.get(key, ""), str), "spec %s must be a string" % key)
    need(spec.get("mode", "walk") in MODES, "spec mode must be walk or trace")
    steps = spec.get("steps")
    need(isinstance(steps, list), "spec steps must be a list")
    need(steps, "spec has no steps")
    if len(steps) > MAX_STEPS:
        raise Split("steps %d > %d, split into named tours" % (len(steps), MAX_STEPS))
    if "stop" in spec:
        stop = spec["stop"]
        need(isinstance(stop, int) and not isinstance(stop, bool) and stop >= 1,
             "spec stop must be an integer >= 1, got %r" % (stop,))
        need(spec.get("mode") == "trace" and len(steps) == 1, "spec stop needs mode trace and exactly one step")
        need(not (isinstance(steps[0], dict) and "jumps" in steps[0]),
             "step 1: a live card (stop) takes no jumps; the builder writes the five debug-walk buttons")
    data = {k: scrub_text(spec[k]) for k in ("title", "mode", "note") if k in spec}  # mode is walk or trace
    data["steps"] = [build_step(i + 1, s, root) for i, s in enumerate(steps)]
    if "stop" in spec:
        data["stop"] = spec["stop"]
    return data


def build(spec, root):
    return fragment(build_data(spec, root))


def fragment(data):
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))
    b64 = base64.b64encode(raw.encode("utf-8")).decode("ascii")
    title = html.escape(data.get("title", "untitled"))
    for ch in (chr(92), "*", ":"):  # backslash, and the '/*' and 'position:fixed' tokens the checker bans
        title = title.replace(ch, "&#%d;" % ord(ch))
    slots = {
        "WID": "w" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:8] + os.urandom(2).hex(),
        "TITLE": title,
        "NSTEPS": str(len(data["steps"])),
        "STOPNUM": str(data.get("stop", "")),
        "CHECKSUM": fnv1a(b64),
        "DATA": "\n".join(b64[j:j + B64_WIDTH] for j in range(0, len(b64), B64_WIDTH)),
    }
    out = SLOTS.sub(lambda m: slots[m.group(0)], LIVE_TEMPLATE if "stop" in data else TEMPLATE)
    if chr(92) in out:
        raise AssertionError("backslash in fragment")
    size = len(out.encode("utf-8"))
    if size > MAX_BYTES:
        raise Split("size %d > %d bytes, split into named tours" % (size, MAX_BYTES))
    return out


LANGS = {".py": "python", ".js": "javascript", ".mjs": "javascript", ".ts": "typescript", ".tsx": "tsx",
         ".jsx": "jsx", ".go": "go", ".rs": "rust", ".java": "java", ".kt": "kotlin", ".rb": "ruby", ".sh": "bash",
         ".c": "c", ".h": "c", ".cpp": "cpp", ".cs": "csharp", ".swift": "swift", ".json": "json", ".yaml": "yaml",
         ".yml": "yaml", ".toml": "toml", ".md": "markdown", ".html": "html", ".css": "css", ".sql": "sql"}


def _cell(v):
    return ("null" if v is None else str(v)).replace("\n", " ").replace("|", chr(92) + "|")


def _var_value(v):
    if v["state"] == "changed":
        return "%s → %s" % (_cell(v["before"]), _cell(v["after"]))
    if v["state"] in ("new", "unknown_new"):
        return "new: " + _cell(v["after"])
    if v["state"] == "gone":
        return "gone"
    return _cell(v["after"])


def markdown(data):
    """The no-widget fallback, from the scrubbed data: one block per step, vars as a table in trace mode."""
    trace, n, out = data.get("mode") == "trace", len(data["steps"]), []
    if data.get("title"):
        out += ["**%s**" % data["title"], ""]
    for k, s in enumerate(data["steps"], 1):
        rows = s["code"].split("\n")
        nums = s.get("nums") or list(range(s["start"], s["end"] + 1))
        if trace:
            rows = [r + "  # ◀ %d" % ln if ln in s["focus"] else r for r, ln in zip(rows, nums)]
        fence = "`" * max([3] + [len(m) + 1 for m in re.findall("`+", s["code"])])
        out += ["**Step %d/%d · %s:%d–%d**  %s" % (k, n, s["file"], s["start"], s["end"], s["caption"]),
                fence + LANGS.get(pathlib.PurePath(s["file"]).suffix.lower(), "")] + rows + [fence]
        if s.get("vars"):
            out += ["", s.get("vars_label") or "variables", "", "| name | value |", "|---|---|"]
            out += ["| %s | %s |" % (_cell(v["name"]), _var_value(v)) for v in s["vars"]]
        elif s.get("vars_label"):
            out += ["", s["vars_label"]]
        if s.get("stack"):
            out += ["", "stack: " + " ← ".join("`%s`" % f for f in s["stack"])]
        for j in s.get("jumps") or (live_jumps(data["stop"]) if "stop" in data else []):
            out.append("- %s: `%s`" % (j["label"], j["prompt"]))
        out.append("")
    if data.get("note"):
        out.append(data["note"])
    return "\n".join(out).rstrip("\n") + "\n"


def through_missing_dir(root, rel):
    """True if a folder on the way to rel is missing: POSIX fails nosuchdir/.., Windows resolves it on paper."""
    p = root
    for part in pathlib.PurePath(rel).parts[:-1]:
        p = p / part
        if not p.is_dir():
            return True
    return False


def main(argv=None):
    for stream in (sys.stdin, sys.stdout, sys.stderr):  # a Windows console or redirect defaults to cp1252
        if hasattr(stream, "reconfigure"):  # output keeps a lenient handler: a non-UTF-8 path still prints
            stream.reconfigure(encoding="utf-8", **({} if stream is sys.stdin else {"errors": "backslashreplace"}))
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--spec", required=True, help="spec JSON file, or - for stdin")
    ap.add_argument("--root", required=True, help="directory step files are relative to")
    ap.add_argument("--save", help="also write a standalone .html here")
    ap.add_argument("--markdown", action="store_true", help="print the no-widget markdown fallback instead of the fragment")
    a = ap.parse_args(argv)
    try:
        text = sys.stdin.read() if a.spec == "-" else pathlib.Path(a.spec).read_text(encoding="utf-8")
        data = build_data(json.loads(text, parse_float=JsonFloat), pathlib.Path(a.root).resolve())
        frag = fragment(data)
        if a.save:
            p = pathlib.Path(a.save).expanduser()
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(SAVE_HEAD + frag, encoding="utf-8")
    except Split as e:
        print("SPLIT: %s" % e, file=sys.stderr)
        return 2
    except (SpecError, ValueError, OSError, TypeError, KeyError, AttributeError, RecursionError) as e:
        print("ERROR: %s" % e, file=sys.stderr)
        return 1
    sys.stdout.write(markdown(data) if a.markdown else frag + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
