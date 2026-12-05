import base64, json, os, pathlib, re, subprocess, sys, tempfile, unittest
sys.dont_write_bytecode = True  # keep __pycache__ out of the plugin tree

HERE = pathlib.Path(__file__).resolve().parent
SCRIPTS = HERE.parent.parent / "plugins" / "walk" / "skills" / "walk" / "scripts"
FIX, CART = HERE / "fixtures", HERE / "cart"
DATA_RE = re.compile(r'(id="walk-data-w[0-9a-f]+" data-sum=")([0-9a-f]{8})(">)([^<]*)(</script>)')
sys.path.insert(0, str(SCRIPTS))
import build_stepper  # noqa: E402
import check_widget  # noqa: E402


def build(spec, root, save=None):
    cmd = [sys.executable, str(SCRIPTS / "build_stepper.py"), "--spec", str(FIX / spec), "--root", str(root)]
    if save:
        cmd += ["--save", str(save)]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return r.stdout


def mutate(frag, fn):
    """Re-encode the data block after fn(data), with a matching sum and unwrapped base64."""
    def repl(m):
        data = json.loads(base64.b64decode("".join(m.group(4).split())).decode("utf-8"))
        fn(data)
        b64 = base64.b64encode(json.dumps(data, ensure_ascii=False).encode("utf-8")).decode("ascii")
        return m.group(1) + build_stepper.fnv1a(b64) + m.group(3) + b64 + m.group(5)
    return DATA_RE.sub(repl, frag)


class CheckWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = pathlib.Path(cls.tmp.name)
        cls.basic = build("spec_basic.json", CART)
        cls.hostile = build("spec_hostile.json", FIX)
        cls.long = build("spec_long.json", FIX)
        cls.live = build("spec_live.json", CART)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def check(self, text, root=None, name="w.html"):
        p = self.dir / name
        p.write_text(text, encoding="utf-8")
        return self.check_path(p, root)

    def check_path(self, p, root=None):
        cmd = [sys.executable, str(SCRIPTS / "check_widget.py"), str(p)] + (["--root", str(root)] if root else [])
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
        self.assertNotIn("Traceback", r.stderr)
        return r.returncode, r.stdout.strip()

    def test_good_passes(self):
        self.assertEqual(self.check(self.basic), (0, "OK 1 steps"))

    def test_backslash(self):
        self.assertIn("FAIL backslash", self.check(self.basic.replace("String.fromCharCode(10)", '"' + chr(92) + 'n"'))[1])

    def test_markup_outside_data(self):
        self.assertIn("FAIL markup", self.check(self.basic.replace("<h2 ", "<!-- x --><h2 "))[1])

    def test_markup_inside_data_ok(self):
        self.assertEqual(self.check(self.hostile, root=FIX), (0, "OK 1 steps"))

    def test_cap_lines(self):
        def f(d):
            s = d["steps"][0]; s["code"] = "\n".join(["x"] * 25); s["start"], s["end"] = 1, 25
        self.assertIn("FAIL cap_lines: step 1 has 25 > 24", self.check(mutate(self.basic, f))[1])

    def test_cap_caption(self):
        self.assertIn("FAIL cap_caption", self.check(mutate(self.basic, lambda d: d["steps"][0].update(caption="c" * 281)))[1])

    def test_cap_size(self):
        self.assertIn("FAIL cap_size", self.check(self.basic.replace("</h2>", "</h2>" + "<p></p>" * 5000))[1])

    def test_cap_steps(self):
        self.assertIn("FAIL cap_steps", self.check(mutate(self.basic, lambda d: d.update(steps=d["steps"] * 13)))[1])

    def test_focus(self):
        self.assertIn("FAIL focus", self.check(mutate(self.basic, lambda d: d["steps"][0].update(focus=[99])))[1])

    def test_lines(self):
        self.assertIn("FAIL lines", self.check(mutate(self.basic, lambda d: d["steps"][0].update(end=20)))[1])

    def test_drift(self):
        drifted = mutate(self.basic, lambda d: d["steps"][0].update(code=d["steps"][0]["code"].replace("items", "things")))
        self.assertEqual(self.check(drifted)[0], 0)
        self.assertIn("FAIL drift", self.check(drifted, root=CART)[1])

    def test_saved_file_passes(self):
        p = self.dir / "saved.html"
        build("spec_basic.json", CART, save=p)
        self.assertEqual(self.check(p.read_text(encoding="utf-8"), root=CART), (0, "OK 1 steps"))

    def test_unwrapped_base64_passes(self):
        self.assertEqual(self.check(mutate(self.long, lambda d: None), root=FIX), (0, "OK 1 steps"))
        self.assertEqual(self.check(self.long, root=FIX), (0, "OK 1 steps"))

    def test_checksum(self):
        m = DATA_RE.search(self.basic)
        i = m.start(4) + 40
        bad = self.basic[:i] + ("A" if self.basic[i] != "A" else "B") + self.basic[i + 1:]
        self.assertIn("FAIL checksum", self.check(bad)[1])
        wrong = "00000000" if m.group(2) != "00000000" else "11111111"
        self.assertIn("FAIL checksum", self.check(self.basic.replace('data-sum="%s"' % m.group(2), 'data-sum="%s"' % wrong))[1])
        self.assertIn("FAIL checksum", self.check(self.basic.replace(' data-sum="%s"' % m.group(2), ""))[1])

    def test_size_at_cap_passes(self):
        frag = self.basic.rstrip("\n")
        pad = check_widget.MAX_BYTES - len(frag.encode("utf-8"))
        at_cap = frag.replace("</h2>", "</h2>" + " " * pad, 1) + "\n"
        self.assertEqual(self.check(at_cap), (0, "OK 1 steps"))
        self.assertIn("FAIL cap_size", self.check(at_cap.replace("</h2>", "</h2> ", 1))[1])

    def test_secret_rule(self):
        leaked = mutate(self.basic, lambda d: d["steps"][0].update(file="deploy/.env"))
        self.assertIn("FAIL secret: step 1", self.check(leaked)[1])

    def test_secret_value_rule(self):
        def leak(field, value):
            def f(d):
                d["steps"][0][field] = value
            return f
        def var(name, value):
            return [{"name": name, "before": None, "after": value, "state": "new"}]
        for field, value in (("vars", var("k", "'sk-l" "ive-demo-0000'")),
                             ("vars", [{"name": "c", "before": "{'password': 'hunter2'}", "after": "1", "state": "changed"}]),
                             ("stack", ["f(token='ghp_" "abcdefghijklmnopqrstuvwxyz0123')  a.py:1"]),
                             ("vars", var("r", "{'accessToken': 'Zx9pQ2mNabcdef77'}")),
                             ("vars", var("f", "[('password', 'hunter2pass')]")),
                             ("vars", var("b", "{b'password': b'hunter2pass'}")),
                             ("vars", var("u", "ParseResult(netloc='admin:hunter2pass@db:5432')")),
                             ("vars", var("e", "'DB_PASSWORD=letmein'")),
                             ("vars", var("argv", "['app', '--password=hunter2pass']")),
                             ("vars", var("smtp_password", "'hunter2pass'")),
                             ("vars", var("db_pass", "'hunter2pass'")),
                             ("vars", var("pwd", "'hunter2pass'")),
                             ("vars", var("slack_bot_token", "'hunter2pass'"))):
            self.assertIn("FAIL secret_value: step 1", self.check(mutate(self.basic, leak(field, value)))[1], value)
        self.assertIn("FAIL secret_value: note", self.check(mutate(self.basic, lambda d: d.update(note="AKIA" "ABCDEFGHIJKLMNOP")))[1])
        for ok in (var("k", "<redacted:sensitive-name>"), var("smtp_password", "<redacted:by-walk>"), var("x", "'hunter2'"),
                   var("pwd", "'ab'")):
            self.assertEqual(self.check(mutate(self.basic, leak("vars", ok))), (0, "OK 1 steps"), ok)

    def test_prose_in_agent_text_passes(self):
        prose = ["if password == stored_hash", "key=itemgetter(1)", "session = requests.Session()", "token = get_token()"]
        def f(d):
            d.update(title=prose[0], note=prose[1])
            d["steps"][0].update(caption=prose[2], vars_label=prose[3], stack=prose,
                                 jumps=[{"label": c, "prompt": "walk: " + c} for c in prose])
        self.assertEqual(self.check(mutate(self.basic, f)), (0, "OK 1 steps"))

    def test_secret_value_every_text_field(self):
        sec = "sk-l" "ive-demo-0000"
        cases = {
            "caption": lambda d: d["steps"][0].update(caption="bad key " + sec),
            "vars_label": lambda d: d["steps"][0].update(vars_label="seen " + sec),
            "jump label": lambda d: d["steps"][0].update(jumps=[{"label": sec, "prompt": "walk: x"}]),
            "jump prompt": lambda d: d["steps"][0].update(jumps=[{"label": "x", "prompt": "walk: why " + sec}]),
            "title": lambda d: d.update(title="t " + sec),
        }
        for what, fn in cases.items():
            self.assertIn("FAIL secret_value", self.check(mutate(self.basic, fn))[1], what)
        h2 = re.sub(r"(<h2[^>]*>Code walkthrough: )", lambda m: m.group(1) + sec + " ", self.basic, count=1)
        self.assertIn("FAIL secret_value: title", self.check(h2)[1])

    def test_secret_rule_pem_content(self):
        pem = "----" "-BEGIN RSA PRIVATE KEY-----"
        def f(d):
            d["steps"][0].update(file="conf/app.json", start=1, end=2, focus=[1], code='{"k": "x",\n"pk": "%s"}' % pem, nums=[1, 2])
        self.assertIn("FAIL secret: step 1", self.check(mutate(self.basic, f))[1])
        with tempfile.TemporaryDirectory() as d:
            root = pathlib.Path(d)
            (root / "k.json").write_text('{"k": 1,\n"pk": "%s' % pem + chr(92) + 'nMII"}\n', encoding="utf-8")
            def g(data):
                data["steps"][0].update(file="k.json", start=1, end=1, focus=[1], code='{"k": 1,', nums=[1])
            self.assertIn("FAIL secret: step 1", self.check(mutate(self.basic, g), root=root)[1])

    def test_nan_is_malformed(self):
        bad = mutate(self.basic, lambda d: d["steps"][0].update(vars=[{"name": "p", "before": None, "after": float("nan"), "state": "new"}]))
        self.assertIn("FAIL malformed", self.check(bad)[1])

    def test_non_ascii_in_data_is_checksum_fail(self):
        m = DATA_RE.search(self.basic)
        for ch in ("é", chr(0xA0), chr(0x2028)):
            bad = self.basic[:m.start(4)] + ch + self.basic[m.start(4):]
            code, out = self.check(bad)
            self.assertEqual(code, 1, ch)
            self.assertIn("FAIL checksum", out, ch)

    def test_return_var_with_leading_space(self):
        rv = [{"name": "  (return) f", "before": None, "after": "1", "state": "new"}]
        self.assertIn("FAIL return_var", self.check(mutate(self.basic, lambda d: d["steps"][0].update(vars=rv)))[1])

    def test_nums_not_increasing(self):
        self.assertIn("FAIL nums: step 1", self.check(mutate(self.basic, lambda d: d["steps"][0].update(nums=[3, 5, 4, 6, 7, 8])))[1])
        self.assertIn("FAIL nums: step 1", self.check(mutate(self.basic, lambda d: d["steps"][0].update(nums=[3, 4, 5, 6, 7, 99])))[1])

    def test_marker_gap(self):
        bad = mutate(self.long, lambda d: d["steps"][0].update(code=d["steps"][0]["code"].replace("… 40 lines …", "… 39 lines …")))
        self.assertIn("FAIL nums: step 1", self.check(bad)[1])
        bad = mutate(self.long, lambda d: d["steps"][0].update(code=d["steps"][0]["code"].replace("… 40 lines …", "hidden")))
        self.assertIn("FAIL nums: step 1", self.check(bad)[1])

    def test_malformed_step(self):
        self.assertIn("FAIL malformed: step 1", self.check(mutate(self.basic, lambda d: d["steps"].__setitem__(0, {"code": 5})))[1])
        self.assertIn("FAIL malformed: step 1", self.check(mutate(self.basic, lambda d: d["steps"].__setitem__(0, "x")))[1])
        self.assertIn("FAIL malformed", self.check(mutate(self.basic, lambda d: d.update(steps=7)))[1])

    def test_mode_and_state_enums(self):
        bad_state = [{"name": "a", "before": None, "after": "1", "state": "sk-l" "ive-demo-0000"}]
        self.assertIn("FAIL malformed: step 1", self.check(mutate(self.basic, lambda d: d["steps"][0].update(vars=bad_state)))[1])
        self.assertIn("FAIL malformed: mode", self.check(mutate(self.basic, lambda d: d.update(mode="trace AKIA" "ABCDEFGHIJKLMNOP")))[1])
        ok = [{"name": "a", "before": None, "after": "1", "state": "new"}]
        self.assertEqual(self.check(mutate(self.basic, lambda d: d.update(mode="trace") or d["steps"][0].update(vars=ok))),
                         (0, "OK 1 steps"))

    def test_live_card(self):
        self.assertEqual(self.check(self.live, root=CART), (0, "OK 1 steps"))
        for fn in (lambda d: d.update(stop=0), lambda d: d.update(stop="3"), lambda d: d.update(stop=True),
                   lambda d: d.update(mode="walk"), lambda d: d.update(steps=d["steps"] * 2),
                   lambda d: d["steps"][0].update(jumps=build_stepper.live_jumps(3))):
            code, out = self.check(mutate(self.live, fn), root=CART)
            self.assertEqual(code, 1, out)
            self.assertIn("FAIL malformed", out)
        self.assertIn("FAIL malformed", self.check(mutate(self.basic, lambda d: d.update(stop=1)))[1])

    def test_missing_file(self):
        code, out = self.check_path(self.dir / "nope.html")
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith("FAIL missing"), out)

    def test_docstring_lists_every_rule(self):
        src = (SCRIPTS / "check_widget.py").read_text(encoding="utf-8")
        rules = set(re.findall(r'(?:append\("|"FAIL )([a-z_]+): ', src))
        self.assertTrue({"return_var", "secret", "secret_value", "checksum", "malformed", "nums", "missing"} <= rules, rules)
        for r in rules:
            self.assertIn(r, check_widget.__doc__, r)


class LegacyConsoleEncodingTests(unittest.TestCase):
    """A Windows console or redirect defaults to cp1252: findings that name a path must still print, as utf-8."""
    ENV = dict(os.environ, PYTHONIOENCODING="cp1252")

    def lint(self, path):
        r = subprocess.run([sys.executable, str(SCRIPTS / "check_widget.py"), str(path)], capture_output=True, env=self.ENV)
        self.assertNotIn(b"Traceback", r.stderr)
        return r.returncode, r.stdout.decode("utf-8").strip()

    def test_good_fragment(self):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / "w.html"
            p.write_text(build("spec_basic.json", CART), encoding="utf-8")
            self.assertEqual(self.lint(p), (0, "OK 1 steps"))

    def test_finding_with_non_ascii_path(self):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / "walk \u2192 \u25c0.html"
            code, out = self.lint(p)
            self.assertEqual(code, 1, out)
            self.assertTrue(out.startswith("FAIL missing"), out)
            self.assertIn("walk \u2192 \u25c0.html", out)


if __name__ == "__main__":
    unittest.main()
