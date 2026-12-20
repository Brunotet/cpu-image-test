"""Offline tests for tools/patch_kernel.py. Run: python3 -I tools/test_patch_kernel.py"""
import base64, http.server, json, os, sys, tempfile, threading, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import patch_kernel as pk

FIX = open(os.path.join(HERE, "fixtures", "qwen_kernel_2026-11-30.py"), encoding="utf-8").read()
HELPER = open(os.path.join(HERE, "real_item_kernel_snippet.py"), encoding="utf-8").read()


def kdir(src, code_file="k.py"):
    d = tempfile.mkdtemp()
    json.dump({"id": "x/y", "code_file": code_file}, open(os.path.join(d, "kernel-metadata.json"), "w"))
    open(os.path.join(d, code_file), "w").write(src)
    return d


class PatchReal(unittest.TestCase):
    def test_real_notebook_patched_and_compiles(self):
        new, applied, skipped = pk.patch_source(FIX, HELPER)
        self.assertEqual(applied, ["cli", "http"], skipped)
        compile(new, "k", "exec")
        self.assertEqual(new.count("def http_gen(g, s):"), 1)
        self.assertIn("def _http_gen_plain(g, s):", new)
        self.assertIn("real_cli_run(cmd, genv(g), s, png(s))", new)
        self.assertEqual(new.count(pk.MARK + " begin"), 1)
        # helper sits before the first function that uses it
        self.assertLess(new.index("def real_http_edit"), new.index("def http_gen(g, s):"))
        # SHOTS line (replaced by the workflow) is untouched
        self.assertIn(FIX.split("\n")[1], new)

    def test_idempotent(self):
        new, _, _ = pk.patch_source(FIX, HELPER)
        again, applied, skipped = pk.patch_source(new, HELPER)
        self.assertEqual(again, new)
        self.assertEqual(applied, [])

    def test_unknown_notebook_unchanged(self):
        src = "import os\nprint('hello')\ndef gen(a):\n    return 1\n"
        new, applied, skipped = pk.patch_source(src, HELPER)
        self.assertEqual(new, src)
        self.assertEqual(applied, [])
        self.assertTrue(skipped)

    def test_ambiguous_anchor_unchanged_for_that_part(self):
        src = FIX + "\ndef http_gen(g, s):\n    return None\n"
        new, applied, skipped = pk.patch_source(src, HELPER)
        self.assertNotIn("http", applied)

    def test_run_writes_file_and_ipynb_untouched(self):
        d = kdir(FIX)
        pk.run(d)
        self.assertIn(pk.MARK, open(os.path.join(d, "k.py")).read())
        d2 = kdir("{}", "nb.ipynb")
        pk.run(d2)
        self.assertEqual(open(os.path.join(d2, "nb.ipynb")).read(), "{}")

    def test_broken_result_restored(self):
        bad_helper = "def oops(:\n"
        d = kdir(FIX)
        orig = pk.__dict__["patch_source"]
        pk.run  # uses helper file; emulate compile failure via patch_source stub
        pk.patch_source = lambda s, h: (s + "\ndef (:\n", ["http"], [])
        try:
            pk.run(d)
        finally:
            pk.patch_source = orig
        self.assertEqual(open(os.path.join(d, "k.py")).read(), FIX)


class Behaviour(unittest.TestCase):
    """Exec the patched pieces against a fake sd-server."""

    @classmethod
    def setUpClass(cls):
        cls.hits = []
        outer = cls

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                n = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(n)
                outer.hits.append((self.path, body))
                if self.path.endswith("/edits") and outer.edit_ok:
                    code, img = 200, b"EDIT"
                elif self.path.endswith("/edits"):
                    code, img = 500, b""
                else:
                    code, img = 200, b"PLAIN"
                self.send_response(code)
                self.end_headers()
                if code == 200:
                    self.wfile.write(json.dumps({"data": [{"b64_json": base64.b64encode(img).decode()}]}).encode())

        cls.srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        mini = (
            "import base64, json, urllib.request\nPORT={0:%d}\nSTYLE=', st'\n"
            "def wh(s):\n    return int(s.get('w',1024)), int(s.get('h',576))\n"
            "def http_gen(g, s):\n    w, h = wh(s)\n"
            "    body = json.dumps({'prompt': s['p'] + STYLE}).encode()\n"
            "    req = urllib.request.Request('http://127.0.0.1:%d/v1/images/generations', data=body, headers={'Content-Type': 'application/json'})\n"
            "    resp = json.loads(urllib.request.urlopen(req, timeout=9).read())\n"
            "    return base64.b64decode(resp['data'][0]['b64_json'])\n"
        ) % (cls.port, cls.port)
        new, applied, _ = pk.patch_source(mini, HELPER)
        assert applied == ["http"], applied
        cls.ns = {}
        exec(compile(new, "mini", "exec"), cls.ns)

    edit_ok = True

    def shot(self, ref):
        s = {"n": 1, "p": "with item", "p0": "plain", "w": 64, "h": 64}
        if ref:
            s["ref_b64"] = base64.b64encode(b"\xff\xd8jpg").decode()
        return s

    def test_no_ref_is_plain_only(self):
        self.hits.clear()
        self.assertEqual(self.ns["http_gen"](0, self.shot(False)), b"PLAIN")
        self.assertEqual([h[0] for h in self.hits], ["/v1/images/generations"])

    def test_ref_uses_edits_with_image(self):
        type(self).edit_ok = True
        self.hits.clear()
        self.assertEqual(self.ns["http_gen"](0, self.shot(True)), b"EDIT")
        path, body = self.hits[0]
        self.assertEqual(path, "/v1/images/edits")
        self.assertIn(b'name="image[]"', body)
        self.assertIn(b"with item, st", body)

    def test_edit_failure_falls_back_to_plain_with_p0(self):
        type(self).edit_ok = False
        self.hits.clear()
        self.assertEqual(self.ns["http_gen"](0, self.shot(True)), b"PLAIN")
        self.assertEqual([h[0] for h in self.hits], ["/v1/images/edits", "/v1/images/generations"])
        self.assertIn(b"plain, st", self.hits[1][1])
        type(self).edit_ok = True

    def test_bad_ref_b64_never_raises(self):
        s = self.shot(True)
        s["ref_b64"] = "!!!not base64!!!"
        self.assertIsNone(self.ns["real_http_edit"](self.port, s, "x", 1, 1))


class Cli(unittest.TestCase):
    def test_cli_retry_without_item(self):
        ns = {}
        exec(compile(HELPER, "h", "exec"), ns)
        calls = []

        class R:
            def __init__(s, rc): s.returncode, s.stdout, s.stderr = rc, "", ""

        def fake_run(cmd, **kw):
            calls.append(list(cmd))
            return R(1 if "-r" in cmd else 0)
        ns["subprocess"].run = fake_run
        s = {"n": 2, "p": "P-item", "p0": "P0", "ref_b64": base64.b64encode(b"x").decode()}
        r = ns["real_cli_run"](["sd", "-p", "P-item, st", "-o", "/nonexistent/o.png"], {}, s, "/nonexistent/o.png")
        self.assertEqual(r.returncode, 0)
        self.assertIn("-r", calls[0])
        self.assertNotIn("-r", calls[1])
        self.assertIn("P0, st", calls[1])


if __name__ == "__main__":
    unittest.main(verbosity=1)
