import base64, json, os, pathlib, re, shutil, subprocess, sys, tempfile, unittest
sys.dont_write_bytecode = True  # keep __pycache__ out of the plugin tree

HERE = pathlib.Path(__file__).resolve().parent
SKILL = HERE.parent.parent / "plugins" / "walk" / "skills" / "walk"
SCRIPT = SKILL / "scripts" / "build_stepper.py"
FIX = HERE / "fixtures"
CART = HERE / "cart"
ROOT = {"spec_basic": CART, "spec_secret": CART, "spec_too_many": CART, "spec_outside": CART,
        "spec_hostile": FIX, "spec_long": FIX, "spec_trace_return": CART, "spec_scrub": CART,
        "spec_live": CART}
sys.path.insert(0, str(SCRIPT.parent))
import build_stepper  # noqa: E402

DAMAGED = "Data damaged in transport. Ask Claude to render this tour again."
DATA_RE = re.compile(r'<script type="text/plain" id="walk-data-(w[0-9a-f]+)" data-sum="([0-9a-f]{8})">([^<]*)</script>')


def run(name, save=None):
    cmd = [sys.executable, str(SCRIPT), "--spec", str(FIX / (name + ".json")), "--root", str(ROOT[name])]
    if save:
        cmd += ["--save", str(save)]
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")


def run_spec(spec, root):
    text = spec if isinstance(spec, str) else json.dumps(spec)
    return subprocess.run([sys.executable, str(SCRIPT), "--spec", "-", "--root", str(root)],
                          input=text, capture_output=True, text=True, encoding="utf-8")


def parse_data(out):
    b64 = "".join(DATA_RE.search(out).group(3).split())
    return json.loads(base64.b64decode(b64).decode("utf-8"))


def widget_id(out):
    return re.search(r'id="walk-(w[0-9a-f]+)"', out).group(1)


def read_lines(path):
    return path.read_bytes().decode("utf-8").replace("\r\n", "\n").split("\n")


def step(file="cart.py", start=3, end=8, **kw):
    return dict({"file": file, "start": start, "end": end, "focus": [start], "caption": "c"}, **kw)


def smoke(path, *args):
    return subprocess.run(["node", str(HERE / "js_smoke.js"), str(path)] + list(args), capture_output=True, text=True, encoding="utf-8")


class BuildStepperTests(unittest.TestCase):
    def test_reads_ranges_from_disk(self):
        data = parse_data(run("spec_basic").stdout)
        self.assertEqual(data["steps"][0]["code"], "\n".join(read_lines(CART / "cart.py")[2:8]))

    def test_hostile_roundtrip(self):
        data = parse_data(run("spec_hostile").stdout)
        expected = (FIX / "hostile.txt").read_bytes().decode("utf-8").replace("\r\n", "\n").rstrip("\n")
        self.assertEqual(data["steps"][0]["code"], expected)
        self.assertEqual(len(data["steps"][0]["code"].split("\n")), 7)

    def test_fragment_has_no_backslash(self):
        out = run("spec_hostile").stdout
        self.assertNotIn(chr(92), out)
        self.assertNotIn("</script><b>", out)

    def test_secret_file_skipped(self):
        r = run("spec_secret")
        self.assertEqual(r.returncode, 0, r.stderr)
        data = parse_data(r.stdout)
        self.assertNotIn("sk-test-123", json.dumps(data))
        self.assertEqual(data["steps"][1]["code"], "(skipped: secret-bearing file)")
        self.assertEqual(data["steps"][1]["caption"], "Config.")

    def test_return_pseudo_vars_dropped(self):
        r = run("spec_trace_return")
        self.assertEqual(r.returncode, 0, r.stderr)
        vars_ = parse_data(r.stdout)["steps"][0]["vars"]
        self.assertEqual([v["name"] for v in vars_], ["api_key"])
        self.assertNotIn("sk-live", json.dumps(vars_))

    def test_elide_row(self):
        step = parse_data(run("spec_long").stdout)["steps"][0]
        rows = step["code"].split("\n")
        self.assertIn("… 40 lines …", rows)
        self.assertLessEqual(len(rows), 24)
        self.assertEqual(len(step["nums"]), len(rows))
        self.assertIsNone(step["nums"][rows.index("… 40 lines …")])
        self.assertEqual(step["nums"][-1], 60)

    def test_rejects_over_cap(self):
        r = run("spec_too_many")
        self.assertEqual(r.returncode, 2)
        self.assertTrue(r.stderr.startswith("SPLIT: steps 13 > 12"), r.stderr)

    def test_rejects_path_outside_root(self):
        r = run("spec_outside")
        self.assertEqual(r.returncode, 1)
        self.assertIn("outside root", r.stderr)

    def test_ids_differ_per_spec(self):
        self.assertNotEqual(widget_id(run("spec_basic").stdout), widget_id(run("spec_hostile").stdout))

    def test_save_wraps_doctype(self):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / "t.html"
            r = run("spec_basic", save=p)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(p.read_text(encoding="utf-8").startswith('<!doctype html><meta charset="utf-8">'))

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_js_runs_on_stub_dom(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("spec_long", "spec_hostile", "spec_secret", "spec_scrub"):
                f = pathlib.Path(d) / (name + ".html")
                f.write_text(run(name).stdout, encoding="utf-8")
                r = smoke(f)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertTrue(r.stdout.startswith("OK "), r.stdout)


class SecretFileTests(unittest.TestCase):
    SECRET = [".env", ".env.local", "prod.env", "app.ENV", ".netrc", ".npmrc", ".pgpass", "id_rsa", "id_rsa.pub",
              "id_ed25519", "id_ecdsa.pub", "cert.pem", "tls.key", "store.p12", "store.pfx", "keys.jks",
              "my_secret.py", "aws_credentials", "api_token.txt", "Tokens.json", "db_password.txt", "passwords.txt",
              "prod.env.bak", "app.env.local", ".s3cfg", ".boto", ".my.cnf", ".dockercfg", "_netrc", "apikeys.yaml"]
    PLAIN = ["cart.py", "README.md", "environment.py", "keyboard.py", "envs"]

    def test_is_secret_names(self):
        for n in self.SECRET:
            self.assertTrue(build_stepper.is_secret(n), n)
        for n in self.PLAIN:
            self.assertFalse(build_stepper.is_secret(n), n)

    def build_tree(self, d, links):
        root = pathlib.Path(d)
        for rel in self.SECRET + ["envs/dev", "secrets/app.json", "conf/.env/app.json", "plain.txt", "ok.py"]:
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("SENTINEL-4242\n", encoding="utf-8")
        for name, target in links.items():
            os.symlink(target, root / name)
        return root

    def test_every_secret_shape_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            root = self.build_tree(d, {"envlink": ".env.local", "notes.txt": "db_password.txt"})
            files = self.SECRET + ["secrets/app.json", "conf/.env/app.json", "envlink", "notes.txt"]
            for k in range(0, len(files), 12):
                r = run_spec({"title": "t", "steps": [step(f, 1, 1) for f in files[k:k + 12]]}, root)
                self.assertEqual(r.returncode, 0, r.stderr)
                data = parse_data(r.stdout)
                self.assertNotIn("SENTINEL", json.dumps(data))
                for s in data["steps"]:
                    self.assertEqual(s["code"], build_stepper.SKIPPED, s["file"])

    def test_symlinked_env_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            root = pathlib.Path(d)
            (root / "envs").mkdir()
            (root / "envs" / "dev").write_text("API_KEY=SENTINEL-4242\n", encoding="utf-8")
            os.symlink("envs/dev", root / ".env")
            r = run_spec({"title": "t", "steps": [step(".env", 1, 1)]}, root)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertNotIn("SENTINEL", json.dumps(parse_data(r.stdout)))

    def test_dangling_secret_symlink_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            root = pathlib.Path(d)
            shutil.copy(CART / "cart.py", root / "cart.py")
            os.symlink(".env.local", root / ".env")
            r = run_spec({"title": "cfg", "steps": [step(".env", 1, 1, caption="Settings come from .env."),
                                                     step("cart.py", 4, 9)]}, root)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(parse_data(r.stdout)["steps"][0]["code"], build_stepper.SKIPPED)
            p = root / "p.html"
            p.write_text(r.stdout, encoding="utf-8")
            c = subprocess.run([sys.executable, str(SCRIPT.parent / "check_widget.py"), str(p), "--root", str(root)],
                               capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(c.stdout.strip(), "OK 2 steps")
            os.symlink("plain.txt", root / "gone.py")
            self.assertEqual(run_spec({"title": "t", "steps": [step("gone.py", 1, 1)]}, root).returncode, 1)

    def test_plain_file_shown(self):
        with tempfile.TemporaryDirectory() as d:
            root = self.build_tree(d, {})
            r = run_spec({"title": "t", "steps": [step("ok.py", 1, 1)]}, root)
            self.assertIn("SENTINEL", parse_data(r.stdout)["steps"][0]["code"])


class ShapeTextTests(unittest.TestCase):
    """Agent-written text: credential shapes are replaced in place, nothing else changes."""
    R = "<redacted:by-walk>"
    BS = chr(92)
    SHAPES = {
        "'sk-l" "ive-demo-0000'": "'%s'" % R,
        "sk_l" "ive_abcdefgh12": R,
        "sk_t" "est_abcdefgh12": R,
        "rk_l" "ive_abcdefgh12345678": R,
        "x ghp_" "abcdefghijklmnopqrstuvwxyz0123456789 y": "x %s y" % R,
        "gith" "ub_pat_11ABCDEFG0123456789_abcdefghij": R,
        "gho_" "abcdefghijklmnopqrst1234": R,
        "ghs_" "abcdefghijklmnopqrst1234": R,
        "AKIA" "ABCDEFGHIJKLMNOP": R,
        "AKIA" "ABCDEFGHIJKLMNOPAKIA" "ABCDEFGHIJKLMNOP": R + R,
        "xoxb" "-1234567890-abcdefghij": R,
        "xapp" "-1-A0123456789-0123456789-abcdef": R,
        "glpa" "t-abcdefghij0123456789": R,
        "npm_" "abcdefghijklmnopqrstuvwxyz0123456789": R,
        "AIza" "SyA1234567890abcdefghijklmnopqrstu": R,
        "eyJh" "bGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.abcdefabcdefabcdef": R,
        "----" "-BEGIN RSA PRIVATE KEY-----" + chr(92) + "nMIIabc" + chr(92) + "n-----END RSA PRIVATE KEY-----": R,
        "'postgres://admin:hunter2pass@db:5432/app'": "'postgres://admin:%s@db:5432/app'" % R,
        "redis://:hunter2pass@cache:6379": "redis://:%s@cache:6379" % R,
        "'postgres://admin:hun@ter2pass@db/app'": "'postgres://admin:%s@db/app'" % R,
    }
    def test_pem_header_in_prose_keeps_the_rest(self):
        self.assertEqual(build_stepper.scrub_text("the ----" "-BEGIN PRIVATE KEY----- header is checked"),
                         "the <redacted:by-walk> header is checked")
        self.assertEqual(build_stepper.scrub_text("----" "-BEGIN PRIVATE KEY-----" + chr(10) + "MIIEvQIBADANBgkqhkiG9w0B" + chr(10) + "then prose"),
                         "<redacted:by-walk>" + chr(10) + "then prose")

    PROSE = ["if password == stored_hash", "key=itemgetter(1)", "session = requests.Session()",
             "token = get_token()", "sorted(items, key=lambda i: i.price)", "the key: qty decides the tier",
             "{'password': 'hunter2'}", "DB_PASSWORD=letmein", "Authorization: Bearer abc.def-ghi",
             "sk_load_settings  pricing.py:7", "uses Basic authentication", "a Bearer token",
             "price went 90.0 → 81.0", "https://example.com/a:b", "git@github.com:org/repo.git",
             "postgres://db:5432", "postgres://db:5432/app", "'http://localhost:8000'",
             "{'password': '<redacted:sensitive-name>'}", "walk: jump into auth.check_password",
             "The server listens on http://localhost:8000.", "Builds the URL as f'http://{host}:{port}'",
             "Redis at redis://cache:6379.", "proxy http://proxy:3128;", "see http://[::1]:8000.",
             "projects with X[:,0]@w", "f = lambda x:x@W", "A[1:2]@B is the block product",
             "FROM python:3.12@sha256:4f2a9c1e", "image: redis:7@sha256:9f8e", "ratio 3:1@60fps",
             "pinned node:20-alpine@sha512:ab12cd",
             "DSN is f'postgresql://{user}:{password}@{host}/{db}'", "postgres://${DB_USER}:${DB_PASS}@${DB_HOST}/app",
             "redis://%s:%s@%s",
             "npm:react@18.2.0", "resource=acct:alice@example.com", "calls sip:alice@example.com",
             "user:alice@example.com logs in", "time 10:30am@office", "named:logo@2x.png",
             "npm:lodash-es@4.17.21", "sip:alice@atlanta.com", "xmpp:romeo@montague.net", "author:octocat@github",
             "f(x:float@decor)", "[a-z]+:word@host", "Map key:value@index"]

    def test_shapes_replaced_in_place(self):
        for raw, want in self.SHAPES.items():
            self.assertEqual(build_stepper.scrub_text(raw), want, raw)
            self.assertTrue(build_stepper.has_shape(raw), raw)
            self.assertEqual(build_stepper.scrub_text(want), want, raw)

    def test_prose_and_key_value_pass_through(self):
        for s in self.PROSE:
            self.assertEqual(build_stepper.scrub_text(s), s)
            self.assertFalse(build_stepper.has_shape(s), s)
        self.assertIsNone(build_stepper.scrub_text(None))
        self.assertEqual(build_stepper.scrub_text(7), 7)

    def test_scrub_is_idempotent(self):
        s = "keys AKIA" "IOSFODNN7EXAMPLErk_live12345678 here"
        once = build_stepper.scrub_text(s)
        self.assertEqual(once, "keys %s%s here" % (self.R, self.R))
        self.assertEqual(build_stepper.scrub_text(once), once)
        self.assertFalse(build_stepper.has_shape(once))
        import random
        rnd = random.Random(7)
        pieces = ["AKIA" "IOSFODNN7EXAMPLE", "rk_live12345678", "sk-l" "ive-demo-0000", "ghp_" + "Q" * 36, "xoxb" "-12345678",
                  "glpa" "t-abcdefghij0123456789", "eyJabcd.efgh.ijkl", "://u:", "pw9word", "@db/", "_", "-", ">", " "]
        for _ in range(3000):
            x = "".join(rnd.choice(pieces) for _ in range(rnd.randint(1, 8)))
            once = build_stepper.scrub_text(x)
            self.assertEqual(build_stepper.scrub_text(once), once, x)

    def test_linear_on_long_text(self):
        import time
        t = time.monotonic()
        for s in ("sk_" * 20000, "://a:" * 20000, "token=" * 20000, "eyJ" + "a" * 50000, "-a:" * 20000 + "@x",
                  "a.b-c_d" * 10000 + "=", "'" + "a" * 50000):
            build_stepper.scrub_text(s)
            build_stepper.redact_value("x", s)
        self.assertLess(time.monotonic() - t, 2)


class RedactValueTests(unittest.TestCase):
    """Debugger values: a sensitive name, a keyword or a shape hides the whole value."""
    R = "<redacted:by-walk>"
    BS = chr(92)

    def test_sensitive_name_hides_any_value(self):
        for name in ("smtp_password", "db_pass", "pwd", "slack_bot_token", "stripe_secret_key", "jwt_secret", "api_key"):
            self.assertEqual(build_stepper.redact_value(name, "'hunter2pass'"), self.R, name)
            self.assertEqual(build_stepper.redact_value(name, 123456), self.R, name)

    def test_keyword_hides_value(self):
        sns = "'{" + self.BS + '"Message' + self.BS + '": ' + self.BS + '"{' + self.BS * 3 + '"password' + \
              self.BS * 3 + '": ' + self.BS * 3 + '"hunter2pass' + self.BS * 3 + '"}' + self.BS + '"}' + "'"
        for raw in ("['app', '--password=hunter2pass']", "'Authorization: Token 9944b091" "99c62bcf9418ad846dd0e4bbdfc6ee4b'",
                    sns, "{'password': 'hunter2'}", "'DB_PASSWORD=hunter2pass" + self.BS + "nAPI_KEY=abc123def456'",
                    "b'SECRET_KEY=s3cr3tvalue'", "token: abc123xyz", "PRICING_API_KEY=abc123def",
                    "{'user': 'a', 'password': 'hunter2pass...", "{'X-Api-Key': 'abc123def456'}",
                    "{'private_key': 'abc123', 'access_key': 'xyz789'}", "'Authorization: Basic dXNlcjpodW50ZXIycGFzcw=='",
                    "{'Credentials': {'AccessKeyId': 'x', 'SecretAccessKey': 'wJalrXUtnFEMI/K7MDENG'}}",
                    "{'idToken': 'x', 'refreshToken': 'AMf-vBxQ2mN7pZ9abcdEFGH1234'}", "{'clientSecret': 'Zx9pQ2mNabcdef77'}",
                    "{'dbPassword': 'hunter2pass'}", "{b'password': b'hunter2pass'}", "[('password', 'hunter2pass')]",
                    "{'Cookie': 'sessionid=8f2a9c1e7b3d4a5f6e7d8c9b0a1f2e3d'}", "{'db.password': 'hunter2pass'}",
                    "Headers({'BEARER': 'x'})", "----" "-BEGIN PGP PRIVATE KEY BLOCK-----" + self.BS + "nlQOYBFabc",
                    "{'session_id': 'abcdef'}", "Client(client_secret='zz')", "if password == stored_hash"):
            self.assertEqual(build_stepper.redact_value("x", raw), self.R, raw)

    CONTRACT_KEYWORDS = ('password', 'passwd', 'passphrase', 'secret', 'token', 'apikey', 'api_key', 'api-key', 'authorization', 'bearer', 'credential', 'private key', 'private_key', 'privatekey', 'private-key', 'cookie', 'session_id', 'sessionid', 'session-id', 'client_secret', 'access_key', 'accesskey', 'access-key', 'api key', 'pass_phrase')

    def test_keyword_list_is_the_contract(self):
        self.assertEqual(build_stepper.SECRET_KEYWORDS, self.CONTRACT_KEYWORDS)
        for k in self.CONTRACT_KEYWORDS:
            for raw in ("{'%s': 'zz9'}" % k.upper(), "'my %s value'" % k, "Cfg(%s='zz9')" % k):
                self.assertEqual(build_stepper.redact_value("x", raw), self.R, raw)

    def test_placeholder_must_be_whole(self):
        for name, raw in (("password", "<redacted:x> but really hunter2pass ghp_" + "Q" * 36),
                          ("k", "<redacted:x> ghp_" "ABCDEFGHIJKLMNOPQRST"), ("x", "<redacted:x> token=abc")):
            self.assertEqual(build_stepper.redact_value(name, raw), self.R, raw)
        for raw in ("<redacted:sensitive-name>", "<redacted:by-walk>", "<redacted:pattern-1>"):
            self.assertEqual(build_stepper.redact_value("password", raw), raw)

    def test_shape_hides_value(self):
        for raw in ShapeTextTests.SHAPES:
            self.assertEqual(build_stepper.redact_value("x", raw), self.R, raw)
        for raw in ("Settings(dsn='postgres://app:hunter2pass@db/x')", "'admin:hunter2pass@db:5432'",
                    "'postgres://admin:hunter2passwordthatislong...'", "netloc=':hunter2pass@cache'",
                    "ParseResult(scheme='postgres', netloc='admin:hunter2pass@db:5432', path='/app')",
                    "netloc='admin:hunter2pass@db:5432'", "npm:react@18.2.0"):
            self.assertEqual(build_stepper.redact_value("x", raw), self.R, raw)

    def test_left_alone(self):
        for name, v in (("api_key", None), ("api_key", "<redacted:sensitive-name>"), ("x", "<redacted:by-walk>"),
                        ("pwd", "'ab'"), ("token", "1234"), ("pwd", True), ("x", "'task-runner-1'"),
                        ("x", "{'author': 'sam', 'qty': 10}"), ("x", "42"), ("x", "'sku-1'"), ("x", "skip_this_one"),
                        ("x", "{'keyboard': 'qwerty'}"), ("x", "[('a', 'b'), ('c', 'd')]"), ("x", "'http://localhost:8000'"),
                        ("price", 90.5), ("items", "[1, 2, 3]")):
            self.assertEqual(build_stepper.redact_value(name, v), v, (name, v))

    def test_documented_limit_innocuous_name_no_keyword_no_shape(self):
        # Shown as is: an innocuous name, no keyword, no shape. stepper.md and the --save warning say so.
        for raw in ("'hunter2'", "['mysql', '-u', 'root', '-phunter2pass']", "{'auth': ('admin', 'hunter2pass')}",
                    "{'user': 'admin', 'pass': 'hunter2pass'}", "{'pw': 'hunter2pass'}",
                    "'session=8f2a9c1e7b3d4a5f6e7d8c9b0a1f2e3d; Path=/'"):
            self.assertEqual(build_stepper.redact_value("x", raw), raw, raw)

    def test_builder_scrubs_vars_stack_note(self):
        r = run("spec_scrub")
        self.assertEqual(r.returncode, 0, r.stderr)
        data = parse_data(r.stdout)
        blob = json.dumps({k: v for k, v in data.items() if k != "steps"}) + json.dumps(
            [{k: v for k, v in s.items() if k != "code"} for s in data["steps"]])
        for raw in ("sk-l" "ive-demo-0000", "hunter2", "ghp_" "abcdefghijklmnopqrstuvwxyz0123456789", "AKIA" "ABCDEFGHIJKLMNOP"):
            self.assertNotIn(raw, blob)
        s = data["steps"][0]
        self.assertEqual([v["name"] for v in s["vars"]], ["api_key", "key", "cfg"])
        self.assertEqual(s["vars"][0]["after"], "<redacted:sensitive-name>")
        self.assertEqual(s["vars"][1], {"name": "key", "before": "'x'", "after": self.R, "state": "changed"})
        self.assertEqual(s["vars"][2]["after"], self.R)
        self.assertEqual(s["stack"], ["connect(token='%s')  pricing.py:8" % self.R, "total  cart.py:15"])
        self.assertEqual(data["note"], "pricing.py:7 → pricing.py:8 (seen %s)" % self.R)

    def test_builder_vars_names_and_state_kept(self):
        s = step("pricing.py", 6, 11, focus=[9], vars=[
            {"name": "smtp_password", "before": None, "after": "'hunter2pass'", "state": "new"},
            {"name": "env", "before": None, "after": "'DB_PASSWORD=letmein'", "state": "new"},
            {"name": "x", "before": None, "after": "'hunter2'", "state": "local"}])
        r = run_spec({"title": "t", "mode": "trace", "steps": [s]}, CART)
        self.assertEqual(r.returncode, 0, r.stderr)
        vars_ = parse_data(r.stdout)["steps"][0]["vars"]
        self.assertEqual([(v["name"], v["after"], v["state"]) for v in vars_],
                         [("smtp_password", self.R, "new"), ("env", self.R, "new"), ("x", "'hunter2'", "local")])


class EveryTextFieldTests(unittest.TestCase):
    RAW = ("sk-l" "ive-demo-0000", "ghp_" "abcdefghijklmnopqrstuvwxyz0123", "hunter2pass", "AKIA" "ABCDEFGHIJKLMNOP")

    def spec(self):
        return {"title": "tour ghp_" "abcdefghijklmnopqrstuvwxyz0123", "mode": "trace", "steps": [
            step("pricing.py", 6, 11, focus=[9],
                 caption="Raised ValueError: bad key sk-l" "ive-demo-0000, url 'postgres://admin:hunter2pass@db/app'",
                 vars_label="seen ghp_" "abcdefghijklmnopqrstuvwxyz0123",
                 vars=[{"name": "price", "before": None, "after": "1", "state": "new"}],
                 jumps=[{"label": "Into ghp_" "abcdefghijklmnopqrstuvwxyz0123", "prompt": "walk: why AKIA" "ABCDEFGHIJKLMNOP"}])]}

    def test_builder_scrubs_caption_title_label_jumps(self):
        r = run_spec(self.spec(), CART)
        self.assertEqual(r.returncode, 0, r.stderr)
        data = parse_data(r.stdout)
        s = data["steps"][0]
        blob = json.dumps({k: v for k, v in s.items() if k != "code"}) + data["title"]
        for raw in self.RAW:
            self.assertNotIn(raw, blob)
        self.assertNotIn("ghp_", r.stdout)
        self.assertEqual(s["caption"], "Raised ValueError: bad key <redacted:by-walk>, url "
                                       "'postgres://admin:<redacted:by-walk>@db/app'")

    def test_prose_captions_unchanged(self):
        prose = ["if password == stored_hash", "key=itemgetter(1)", "session = requests.Session()", "token = get_token()",
                 "The server listens on http://localhost:8000.", "Builds the URL as f'http://{host}:{port}'",
                 "FROM python:3.12@sha256:4f2a9c1e", "f = lambda x:x@W"]
        steps = [step("pricing.py", 6, 11, focus=[9], caption=c, vars_label=c, stack=[c],
                      jumps=[{"label": c, "prompt": "walk: " + c}]) for c in prose]
        r = run_spec({"title": prose[0], "note": prose[3], "steps": steps}, CART)
        self.assertEqual(r.returncode, 0, r.stderr)
        data = parse_data(r.stdout)
        self.assertEqual((data["title"], data["note"]), (prose[0], prose[3]))
        for c, s in zip(prose, data["steps"]):
            self.assertEqual((s["caption"], s["vars_label"], s["stack"], s["jumps"]),
                             (c, c, [c], [{"label": c, "prompt": "walk: " + c}]))

    def test_prose_with_user_at_host_survives_build_and_lint(self):
        cap = ("Pins react-17 to npm:react@17.0.2 and WebFinger resource=acct:alice@example.com; "
               "SIP calls go to sip:alice@atlanta.com")
        with tempfile.TemporaryDirectory() as d:
            r = run_spec({"title": "t", "mode": "trace", "steps": [step("pricing.py", 6, 8, focus=[7], caption=cap)]}, CART)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(parse_data(r.stdout)["steps"][0]["caption"], cap)
            p = pathlib.Path(d) / "p.html"
            p.write_text(r.stdout, encoding="utf-8")
            c = subprocess.run([sys.executable, str(SCRIPT.parent / "check_widget.py"), str(p), "--root", str(CART)],
                               capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(c.stdout.strip(), "OK 1 steps")

    def test_built_caption_passes_lint_after_chained_shapes(self):
        with tempfile.TemporaryDirectory() as d:
            r = run_spec({"title": "t", "steps": [step("pricing.py", 6, 8, focus=[7],
                                                       caption="keys AKIA" "IOSFODNN7EXAMPLErk_live12345678 here")]}, CART)
            self.assertEqual(r.returncode, 0, r.stderr)
            p = pathlib.Path(d) / "p.html"
            p.write_text(r.stdout, encoding="utf-8")
            c = subprocess.run([sys.executable, str(SCRIPT.parent / "check_widget.py"), str(p), "--root", str(CART)],
                               capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(c.stdout.strip(), "OK 1 steps")

    def test_nonfinite_values_rejected(self):
        for bad in ("NaN", "Infinity", "-Infinity"):
            text = json.dumps({"title": "t", "steps": [step("pricing.py", 6, 11, focus=[9], vars=[
                {"name": "price", "before": None, "after": "X", "state": "new"}])]}).replace('"X"', bad)
            r = run_spec(text, CART)
            self.assertEqual(r.returncode, 1, r.stdout[:80] + r.stderr)
            self.assertTrue(r.stderr.startswith("ERROR: "), r.stderr)


class NoBackslashTests(unittest.TestCase):
    def test_every_fixture_spec_builds_backslash_free(self):
        built = 0
        for p in sorted(FIX.glob("spec_*.json")):
            r = run(p.stem)
            if p.stem in ("spec_too_many", "spec_outside"):
                self.assertNotEqual(r.returncode, 0, p.stem)
                continue
            self.assertEqual(r.returncode, 0, p.stem + r.stderr)
            self.assertNotIn(chr(92), r.stdout, p.stem)
            built += 1
        self.assertEqual(built, len(ROOT) - 2)

    def test_backslash_in_values_stays_out_of_fragment(self):
        bs = chr(92)
        s = step("pricing.py", 6, 11, focus=[9], caption="path C:" + bs + "tmp", vars=[
            {"name": "p", "before": None, "after": "'C:" + bs + bs + "tmp" + bs + "n'", "state": "new"}])
        r = run_spec({"title": "a" + bs + "b", "mode": "trace", "steps": [s]}, CART)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(bs, r.stdout)
        self.assertEqual(parse_data(r.stdout)["steps"][0]["vars"][0]["after"], "'C:" + bs + bs + "tmp" + bs + "n'")


class MoreSecretFileTests(unittest.TestCase):
    NAMES = ["id_dsa", "service-account.json", "gcp_service_account.json", ".pypirc", "prod.tfvars", ".htpasswd",
             "kubeconfig", "key.ppk", "AuthKey.p8", "app.keystore", "terraform.tfstate", ".git-credentials",
             ".docker/config.json", ".git/config", ".kube/config", "repo/.git/config"]
    PLAIN = ["config.json", "config", "docker/config.json", "git/config", "app/config.py"]

    def test_secret_path_names(self):
        for n in self.NAMES:
            self.assertTrue(build_stepper.secret_path(n), n)
        for n in self.PLAIN:
            self.assertFalse(build_stepper.secret_path(n), n)

    def test_skipped_and_pem_content_sniffed(self):
        pem = "----" "-BEGIN PRIVATE KEY-----"
        with tempfile.TemporaryDirectory() as d:
            root = pathlib.Path(d)
            for rel in self.NAMES + ["conf/app.json", "ok.py"]:
                p = root / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("SENTINEL-4242\n", encoding="utf-8")
            (root / "conf/app.json").write_text('{"type": "x", "key": "%s' % pem + chr(92) + 'nMIIabc"}' + "\n", encoding="utf-8")
            (root / "id_dsa").write_text(pem.replace("BEGIN PRIVATE", "BEGIN DSA PRIVATE") + "\nMIIabc\n", encoding="utf-8")
            os.symlink(".docker/config.json", root / "settings.json")
            files = self.NAMES + ["conf/app.json", "settings.json"]
            for chunk in (files[:9], files[9:]):
                r = run_spec({"title": "t", "steps": [step(f, 1, 1) for f in chunk]}, root)
                self.assertEqual(r.returncode, 0, r.stderr)
                data = parse_data(r.stdout)
                self.assertNotIn("SENTINEL", json.dumps(data))
                self.assertNotIn("MIIabc", json.dumps(data))
                for s in data["steps"]:
                    self.assertEqual(s["code"], build_stepper.SKIPPED, s["file"])
            r = run_spec({"title": "t", "steps": [step("ok.py", 1, 1)]}, root)
            self.assertIn("SENTINEL", parse_data(r.stdout)["steps"][0]["code"])


class MarkdownTests(unittest.TestCase):
    def md(self, name):
        cmd = [sys.executable, str(SCRIPT), "--spec", str(FIX / (name + ".json")), "--root", str(ROOT[name]), "--markdown"]
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")

    def test_trace_markdown_is_scrubbed(self):
        r = self.md("spec_scrub")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout
        self.assertIn("**Step 1/1 · pricing.py:6–11**  Key loaded.", out)
        self.assertIn("```python", out)
        lines = read_lines(CART / "pricing.py")
        self.assertIn(lines[5] + "\n", out)
        self.assertIn(lines[7] + "  # ◀ 8", out)
        table = out[out.index("| name |"):]
        self.assertIn("| api_key | new: <redacted:sensitive-name> |", table)
        self.assertIn("<redacted:by-walk>", table)
        for raw in ("sk-l" "ive-demo-0000", "hunter2", "(return)"):
            self.assertNotIn(raw, table)
        self.assertNotIn("AKIA", out)
        self.assertNotIn("ghp_", out)

    def test_markdown_secret_step(self):
        r = self.md("spec_secret")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("(skipped: secret-bearing file)", r.stdout)
        self.assertNotIn("sk-test-123", r.stdout)
        self.assertIn("**Step 2/2 · .env.example:1–1**  Config.", r.stdout)
        self.assertNotIn("◀", r.stdout)


class TransportTests(unittest.TestCase):
    def test_fnv1a_vectors(self):
        self.assertEqual(build_stepper.fnv1a(""), "811c9dc5")
        self.assertEqual(build_stepper.fnv1a("a"), "e40c292c")
        self.assertEqual(build_stepper.fnv1a("foobar"), "bf9cf968")

    def test_sum_and_wrapping(self):
        out = run("spec_long").stdout
        m = DATA_RE.search(out)
        body = m.group(3)
        lines = [ln for ln in body.split("\n") if ln]
        self.assertGreater(len(lines), 1)
        self.assertTrue(all(len(ln) <= 76 for ln in lines))
        self.assertEqual(m.group(2), build_stepper.fnv1a("".join(body.split())))

    def test_cap_is_28000_in_both(self):
        import check_widget
        self.assertEqual(build_stepper.MAX_BYTES, 28000)
        self.assertEqual(check_widget.MAX_BYTES, 28000)

    def test_fragment_at_cap_passes(self):
        spec = json.loads((FIX / "spec_basic.json").read_text(encoding="utf-8"))
        size = len(build_stepper.build(spec, CART.resolve()).encode("utf-8"))
        old = build_stepper.MAX_BYTES
        try:
            build_stepper.MAX_BYTES = size
            build_stepper.build(spec, CART.resolve())
            build_stepper.MAX_BYTES = size - 1
            with self.assertRaises(build_stepper.Split):
                build_stepper.build(spec, CART.resolve())
        finally:
            build_stepper.MAX_BYTES = old

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_js_damaged_data_shows_message(self):
        out = run("spec_basic").stdout
        m = DATA_RE.search(out)
        i = m.start(3) + 40
        bad = out[:i] + ("A" if out[i] != "A" else "B") + out[i + 1:]
        with tempfile.TemporaryDirectory() as d:
            good_f, bad_f = pathlib.Path(d) / "good.html", pathlib.Path(d) / "bad.html"
            good_f.write_text(out, encoding="utf-8")
            bad_f.write_text(bad, encoding="utf-8")
            r = smoke(good_f)
            self.assertTrue(r.stdout.startswith("OK "), r.stdout + r.stderr)
            r = smoke(bad_f, "--damaged")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout.strip(), "DAMAGED " + DAMAGED)


class SpecValidationTests(unittest.TestCase):
    def assert_error(self, spec, needle, root=CART):
        r = run_spec(spec, root)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertTrue(r.stderr.startswith("ERROR: "), r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertIn(needle, r.stderr)

    def test_unknown_step_key(self):
        self.assert_error({"title": "t", "steps": [step(code="evil = 1")]}, "code")
        self.assert_error({"title": "t", "steps": [step(nums=[1, 2, 3, 4, 5, 6])]}, "nums")

    def test_unknown_top_key(self):
        self.assert_error({"title": "t", "steps": [step()], "wid": "x"}, "wid")

    def test_non_object_spec(self):
        self.assert_error("[]", "object")
        self.assert_error('"x"', "object")
        self.assert_error({"title": "t", "steps": {"a": 1}}, "steps")
        self.assert_error({"title": "t", "steps": [1]}, "step 1")
        self.assert_error({"title": "t", "steps": [step(vars=[1])]}, "vars")
        self.assert_error({"title": "t", "steps": [step(caption=5)]}, "caption")
        self.assert_error("{not json", "")

    def test_start_end_ints(self):
        data = parse_data(run_spec({"title": "t", "steps": [step(start="3", end=8.0, focus=["5"])]}, CART).stdout)
        s = data["steps"][0]
        self.assertEqual((s["start"], s["end"], s["focus"]), (3, 8, [5]))
        for bad in ("x", 3.5, True, None, "3.0"):
            self.assert_error({"title": "t", "steps": [step(start=bad)]}, "start")

    def test_nums_always_computed(self):
        s = parse_data(run("spec_basic").stdout)["steps"][0]
        self.assertEqual(s["nums"], [3, 4, 5, 6, 7, 8])

    def test_focus_in_elide(self):
        self.assert_error({"title": "t", "steps": [step("long.py", 1, 60, focus=[20], elide=[[10, 49]])]}, "focus", FIX)

    def test_overlapping_elide(self):
        self.assert_error({"title": "t", "steps": [step("long.py", 1, 60, focus=[5], elide=[[10, 30], [20, 49]])]}, "elide", FIX)
        self.assert_error({"title": "t", "steps": [step("long.py", 1, 60, focus=[5], elide=[[10, 49], [10, 49]])]}, "elide", FIX)

    def test_mode_and_state_are_enums(self):
        ghp = "ghp_" + "Q" * 36
        self.assert_error({"title": "t", "mode": "trace " + ghp, "steps": [step()]}, "mode")
        self.assert_error({"title": "t", "mode": "trace", "steps": [step(vars=[
            {"name": "a", "before": None, "after": "1", "state": "local " + ghp}])]}, "state")
        states = ["changed", "new", "unknown_new", "gone", "local", None]
        r = run_spec({"title": "t", "mode": "trace", "steps": [step(vars=[
            {"name": "a%d" % k, "before": "1", "after": "2", "state": st} for k, st in enumerate(states)])]}, CART)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([v["state"] for v in parse_data(r.stdout)["steps"][0]["vars"]], states)

    def test_float_literals_kept_as_written(self):
        text = json.dumps({"title": "t", "mode": "trace", "steps": [step(start=3, end=8, focus=[5], vars=[
            {"name": "a", "before": "A1", "after": "A2", "state": "changed"},
            {"name": "c", "before": None, "after": "C1", "state": "new"}])]})
        for k, v in (("A1", "1E5"), ("A2", "0.1000000000000000055511"), ("C1", "1e16")):
            text = text.replace('"%s"' % k, v)
        text = text.replace('"start": 3', '"start": 3.0').replace('"focus": [5]', '"focus": [5e0]')
        r = run_spec(text, CART)
        self.assertEqual(r.returncode, 0, r.stderr)
        s = parse_data(r.stdout)["steps"][0]
        self.assertEqual((s["start"], s["focus"]), (3, [5]))
        self.assertEqual([(v["before"], v["after"]) for v in s["vars"]],
                         [("1E5", "0.1000000000000000055511"), (None, "1e16")])
        self.assert_error(text.replace('"start": 3.0', '"start": 1e400'), "start")

    def test_path_through_missing_dir_is_error(self):
        self.assert_error({"title": "t", "steps": [step("nosuchdir/../pricing.py", 6, 8, focus=[7])]}, "not found")

    def test_secret_bearing_step_must_exist(self):
        self.assert_error({"title": "t", "steps": [step("secret_ghp_" + "Q" * 36 + "/x.py", 1, 1)]}, "not found")
        self.assert_error({"title": "t", "steps": [step(".env", 1, 1)]}, "not found")

    def test_numbers_kept_as_the_debugger_text(self):
        r = run_spec({"title": "t", "mode": "trace", "steps": [step(vars=[
            {"name": "big", "before": None, "after": 12345678901234567890, "state": "new"},
            {"name": "price", "before": 90.0, "after": -0.0, "state": "changed"},
            {"name": "ok", "before": None, "after": True, "state": "new"}])]}, CART)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([(v["before"], v["after"]) for v in parse_data(r.stdout)["steps"][0]["vars"]],
                         [(None, "12345678901234567890"), ("90.0", "-0.0"), (None, "True")])


LIVE_PROMPTS = ["debug-walk: step over (stop 3)", "debug-walk: step into (stop 3)", "debug-walk: step out (stop 3)",
                "debug-walk: continue (stop 3)", "debug-walk: stop (stop 3)"]
OLD_LIVE_CARD_BYTES = 8486  # the D2 card-3 fragment built with the tour template at an 18-row window


def show(spec_or_name, root=CART):
    """Build, then run js_smoke.js --show on the fragment: its lines after the OK line."""
    r = run(spec_or_name) if isinstance(spec_or_name, str) else run_spec(spec_or_name, root)
    assert r.returncode == 0, r.stderr
    with tempfile.TemporaryDirectory() as d:
        f = pathlib.Path(d) / "f.html"
        f.write_text(r.stdout, encoding="utf-8")
        s = smoke(f, "--show")
    assert s.returncode == 0, s.stderr
    return s.stdout.splitlines()


class LiveCardTests(unittest.TestCase):
    assert_error = SpecValidationTests.assert_error

    def test_live_card_has_no_tour_chrome(self):
        out = run("spec_live").stdout
        for gone in ('id="walk-prev-', 'id="walk-next-', 'id="walk-pos-', "minHeight", "ArrowRight", "Prev and Next"):
            self.assertNotIn(gone, out, gone)
        self.assertIn("Typing about this stop keeps the debugger session", out)
        self.assertRegex(out, r'<h2 class="sr-only">Debugger stop 3: test_bulk_discount \(live\)')

    def test_one_step_tour_hides_navigation(self):
        # js_smoke asserts Prev/Next/position are hidden and the heading says "one step"
        show({"title": "t", "mode": "walk", "steps": [step()]})
        show({"title": "t", "mode": "walk", "steps": [step(), step(start=9, end=12)]})

    def test_live_prompts_follow_any_stop(self):
        spec = json.loads((FIX / "spec_live.json").read_text(encoding="utf-8"))
        spec["stop"] = 7
        lines = show(spec)
        self.assertIn("prompt debug-walk: step over (stop 7)", lines)
        self.assertIn("prompt debug-walk: stop (stop 7)", lines)
        self.assertFalse(any("(stop 3)" in l for l in lines), lines)

    def test_live_buttons_come_from_stop(self):
        data = parse_data(run("spec_live").stdout)
        self.assertEqual(data["stop"], 3)
        self.assertNotIn("jumps", data["steps"][0])  # the live template writes the buttons from stop
        self.assertEqual([j["prompt"] for j in build_stepper.live_jumps(3)], LIVE_PROMPTS)
        self.assertEqual([j["label"] for j in build_stepper.live_jumps(3)],
                         ["Step over", "Step into", "Step out", "Continue", "Stop"])

    def test_live_card_is_small(self):
        size = len(run("spec_live").stdout.rstrip("\n").encode("utf-8"))
        self.assertLess(size, OLD_LIVE_CARD_BYTES * 0.75, size)

    def test_live_markdown_lists_stop_prompts(self):
        r = subprocess.run([sys.executable, str(SCRIPT), "--spec", str(FIX / "spec_live.json"), "--root", str(CART),
                            "--markdown"], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        for p in LIVE_PROMPTS:
            self.assertIn("`%s`" % p, r.stdout)

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_live_card_header_and_prompts(self):
        lines = show("spec_live")
        self.assertEqual(lines[0], "OK 1 11")
        self.assertIn("header Stop 3 · pricing.py:7", lines)
        self.assertEqual([ln[len("prompt "):] for ln in lines if ln.startswith("prompt debug-walk:")], LIVE_PROMPTS)
        self.assertIn("prompt walk: go deeper on step 1 (pricing.py:7)", lines)
        self.assertIn("prompt walk: explain pricing.py:2 (step 1)", lines)
        self.assertEqual(lines[-1], "stop button set apart")

    def test_stop_validation(self):
        live = json.loads((FIX / "spec_live.json").read_text(encoding="utf-8"))
        for bad in (0, -1, "x", True, 2.5, None):
            self.assert_error(dict(live, stop=bad), "stop")
        self.assert_error(dict(live, mode="walk"), "stop")
        self.assert_error({k: v for k, v in live.items() if k != "mode"}, "stop")
        self.assert_error(dict(live, steps=live["steps"] * 2), "stop")
        jumps = [{"label": "Step over", "prompt": "debug-walk: step over"}]
        self.assert_error(dict(live, steps=[dict(live["steps"][0], jumps=jumps)]), "jumps")
        self.assert_error(dict(live, stops=3), "stops")


class TourPromptTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_deeper_prompt_carries_file_line(self):
        self.assertIn("prompt walk: go deeper on step 1 (cart.py:5)", show("spec_basic"))
        spec = {"title": "t", "steps": [step("cart.py", 3, 8, focus=[6]), step("pricing.py", 6, 11, focus=[]),
                                        step("cart.py", 3, 8, focus=[7, 4])]}
        lines = show(spec)
        self.assertIn("prompt walk: go deeper on step 1 (cart.py:6)", lines)
        self.assertIn("prompt walk: go deeper on step 2 (pricing.py:6)", lines)
        self.assertIn("prompt walk: go deeper on step 3 (cart.py:7)", lines)

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_nothing_changed_label_shown(self):
        label = "nothing changed on the previous line"
        spec = {"title": "t", "mode": "trace", "steps": [
            step("pricing.py", 6, 11, focus=[9], vars=[{"name": "price", "before": "1", "after": "2", "state": "changed"}],
                 vars_label="changed by the previous line"),
            step("pricing.py", 6, 11, focus=[10], vars=[], vars_label=label)]}
        lines = show(spec)
        self.assertIn("vars 1 changed by the previous line", lines)
        self.assertIn("vars 2 " + label, lines)
        live = json.loads((FIX / "spec_live.json").read_text(encoding="utf-8"))
        live["steps"][0].update(vars=[], vars_label=label)
        self.assertIn("vars 1 " + label, show(live))


class DocTests(unittest.TestCase):
    STEPPER = (SKILL / "stepper.md").read_text(encoding="utf-8")
    DEBUG = (SKILL.parent / "debug-walk" / "SKILL.md").read_text(encoding="utf-8")

    def test_exception_message_uses_the_vars_test(self):
        for doc in (self.STEPPER, self.DEBUG):
            self.assertNotIn("no credential-shaped value", doc)
            self.assertIn("no credential keyword or shape", doc)

    def test_captions_never_quote_debugger_values(self):
        self.assertNotIn("unless it is already a `vars` row", self.STEPPER)
        self.assertIn("never quote a debugger value in a caption, title, note or jump", self.STEPPER)

    def test_review_doc_fixes(self):
        self.assertNotIn("The one exception", self.STEPPER)
        self.assertIn("The exceptions: an exception message (mapping table), the top out-of-root frame as "
                      "`function file:line`, and the exit code.", self.STEPPER)
        self.assertNotIn("about 9 stops", self.STEPPER)
        self.assertNotIn("12 stops at ±11", self.DEBUG)
        self.assertIn('(`x = "hunter2"`) is shown.', self.STEPPER)
        self.assertIn("dangling", self.STEPPER)
        self.assertIn("b = 0: use line 1", (SKILL / "SKILL.md").read_text(encoding="utf-8"))

    def test_limits_and_live_rules_written(self):
        self.assertIn("With `--live`", self.STEPPER)
        self.assertIn("with no live session", self.DEBUG)
        self.assertIn("no new-side lines", (SKILL / "SKILL.md").read_text(encoding="utf-8"))

    def test_prompt_formats_documented(self):
        walk = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("`walk: go deeper on step <k> (<file>:<line>)`", self.STEPPER)
        self.assertIn("`debug-walk: step over (stop <n>)`", self.STEPPER)
        self.assertNotIn("| `walk: go deeper on step <k>` |", self.STEPPER)
        self.assertIn("`walk: go deeper on step k (<file>:<line>)`", walk)
        self.assertIn("(stop N)", self.DEBUG)
        self.assertIn("stale", self.DEBUG)
        self.assertNotIn("Any other message: close the session", self.DEBUG)
        self.assertIn("`line − 5` and `line + 5`", self.STEPPER)


class MinorTests(unittest.TestCase):
    def test_title_cannot_inject(self):
        r = run_spec({"title": "DATA WID", "steps": [step()]}, CART)
        h2 = re.search(r"<h2[^>]*>(.*?)</h2>", r.stdout).group(1)
        self.assertLess(len(h2), 120, h2)
        self.assertIn("DATA WID", h2)

    def test_same_tour_distinct_ids(self):
        a, b = widget_id(run("spec_basic").stdout), widget_id(run("spec_basic").stdout)
        self.assertNotEqual(a, b)
        self.assertEqual(a[:9], b[:9])

    def test_split_on_stderr(self):
        r = run("spec_too_many")
        self.assertEqual(r.stdout, "")


class EdgeTests(unittest.TestCase):
    assert_error = SpecValidationTests.assert_error

    def test_no_line_past_eof(self):
        n = len((CART / "pricing.py").read_text(encoding="utf-8").splitlines())
        self.assertEqual(run_spec({"title": "t", "steps": [step("pricing.py", n - 1, n, focus=[n])]}, CART).returncode, 0)
        self.assert_error({"title": "t", "steps": [step("pricing.py", n - 1, n + 1, focus=[n + 1])]}, "lines")

    def test_lone_cr_numbered_like_python(self):
        with tempfile.TemporaryDirectory() as d:
            root = pathlib.Path(d)
            (root / "cr.py").write_bytes(b"a = 1\rb = 2\nc = 3\nimport sys; print(sys._getframe().f_lineno)\n")
            lineno = subprocess.run([sys.executable, str(root / "cr.py")], capture_output=True, text=True).stdout.strip()
            self.assertEqual(lineno, "4")
            r = run_spec({"title": "t", "steps": [step("cr.py", 1, 4, focus=[3])]}, root)
            self.assertEqual(r.returncode, 0, r.stderr)
            s = parse_data(r.stdout)["steps"][0]
            self.assertEqual(s["code"].split("\n"), ["a = 1", "b = 2", "c = 3", "import sys; print(sys._getframe().f_lineno)"])
            self.assertEqual(s["nums"], [1, 2, 3, 4])
            p = root / "cr.html"
            p.write_text(r.stdout, encoding="utf-8")
            c = subprocess.run([sys.executable, str(SCRIPT.parent / "check_widget.py"), str(p), "--root", str(root)],
                               capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(c.stdout.strip(), "OK 1 steps")
            self.assertEqual(run_spec({"title": "t", "steps": [step("cr.py", 1, 5, focus=[3])]}, root).returncode, 1)

    def test_deep_nesting_is_error(self):
        self.assert_error("[" * 200000 + "]" * 200000, "")

    def test_save_to_directory_is_error(self):
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run([sys.executable, str(SCRIPT), "--spec", str(FIX / "spec_basic.json"), "--root", str(CART),
                                "--save", d], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 1, r.stderr)
            self.assertTrue(r.stderr.startswith("ERROR: "), r.stderr)

    def test_title_banned_tokens_pass_lint(self):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / "t.html"
            r = run_spec({"title": "glob /* and position:fixed and position: fixed", "steps": [step()]}, CART)
            self.assertEqual(r.returncode, 0, r.stderr)
            p.write_text(r.stdout, encoding="utf-8")
            c = subprocess.run([sys.executable, str(SCRIPT.parent / "check_widget.py"), str(p), "--root", str(CART)],
                               capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(c.stdout.strip(), "OK 1 steps")

    def test_jump_cap(self):
        j = {"label": "a", "prompt": "walk: a"}
        self.assertEqual(run_spec({"title": "t", "steps": [step(jumps=[j] * 5)]}, CART).returncode, 0)
        self.assert_error({"title": "t", "steps": [step(jumps=[j] * 6)]}, "jumps")


class LegacyConsoleEncodingTests(unittest.TestCase):
    """A Windows console or redirect defaults to cp1252, which has no arrows: output must still be utf-8."""
    ENV = dict(os.environ, PYTHONIOENCODING="cp1252")

    def run_cp1252(self, args, stdin=None):
        r = subprocess.run([sys.executable, str(SCRIPT)] + args, input=stdin, capture_output=True, env=self.ENV)
        self.assertNotIn(b"Traceback", r.stderr)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        return r.stdout.decode("utf-8").replace("\r\n", "\n")

    def test_fragment_from_stdin(self):
        caption = "Arrows \u2192 \u25c0 \u2197 and caf\u00e9."
        spec = json.dumps({"title": "t", "steps": [step(caption=caption)]}, ensure_ascii=False).encode("utf-8")
        out = self.run_cp1252(["--spec", "-", "--root", str(CART)], stdin=spec)
        self.assertIn("\u2192", out)
        self.assertEqual(parse_data(out)["steps"][0]["caption"], caption)

    def test_markdown_trace(self):
        out = self.run_cp1252(["--spec", str(FIX / "spec_trace_return.json"), "--root", str(CART), "--markdown"])
        self.assertIn("**Step 1/1 \u00b7 pricing.py:6\u201311**", out)
        self.assertIn("  # \u25c0 8", out)


if __name__ == "__main__":
    unittest.main()
