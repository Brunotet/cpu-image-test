#!/usr/bin/env python3
"""Inject real-item reference support into the pulled Kaggle kernel source.

usage: patch_kernel.py <kernel_dir>      (dir made by `kaggle kernels pull -p k -m`)

The notebook (simoncreaty/episode-images-qwen) renders with sd-server over HTTP
(/v1/images/generations) and falls back to sd-cli. We only touch it when ALL anchors of
a part match exactly once; otherwise that part is left alone and a clear message is
printed. The result must still compile, else the original is restored. The script
never exits non-zero: worst case the notebook is unchanged (= images without item).
"""
import ast
import json
import os
import sys

MARK = "# REAL-ITEM PATCH"
HERE = os.path.dirname(os.path.abspath(__file__))

HTTP_DEF = "def http_gen(g, s):"
HTTP_URL = "/v1/images/generations"
HTTP_RET = "return base64.b64decode(resp['data'][0]['b64_json'])"
CLI_RUN = "r = subprocess.run(cmd, env=genv(g), capture_output=True, text=True)"

HTTP_WRAPPER = [
    "def http_gen(g, s):",
    "    if s.get('ref_b64'):",
    "        data = real_http_edit(PORT[g], s, s['p'] + STYLE, *wh(s))",
    "        if data:",
    "            return data",
    "        print('real item: plain render for shot', s.get('n'), flush=True)",
    "        s = dict(s, p=s.get('p0', s['p']))",
    "    return _http_gen_plain(g, s)",
]


def say(*a):
    print("[patch_kernel]", *a, flush=True)


def only(lines, pred):
    return [i for i, l in enumerate(lines) if pred(l)]


def patch_source(src, helper):
    """Return (new_src, applied_list, skipped_list)."""
    if MARK in src:
        return src, [], ["already patched"]
    lines = src.split("\n")
    applied, skipped = [], []
    http_i = only(lines, lambda l: l.rstrip() == HTTP_DEF)
    url_i = only(lines, lambda l: HTTP_URL in l)
    ret_i = only(lines, lambda l: l.strip() == HTTP_RET)
    cli_i = only(lines, lambda l: l.strip() == CLI_RUN)

    http_ok = (len(http_i) == 1 and len(url_i) == 1 and len(ret_i) == 1
               and http_i[0] < url_i[0] < ret_i[0] <= http_i[0] + 8
               and "PORT" in src and "STYLE" in src and "def wh(" in src)
    if not http_ok:
        skipped.append("http: anchors not found exactly once (def http_gen / %s / return b64)" % HTTP_URL)
    cli_ok = len(cli_i) == 1 and "BIN_CLI" in src and any("'-p'" in l for l in lines[max(0, cli_i[0] - 4):cli_i[0]])
    if not cli_ok:
        skipped.append("cli: anchor '%s' not found exactly once" % CLI_RUN)
    if not (http_ok or cli_ok):
        return src, [], skipped

    # edit from the bottom up so indexes stay valid
    if cli_ok:
        i = cli_i[0]
        ind = lines[i][: len(lines[i]) - len(lines[i].lstrip())]
        lines[i] = ind + "r = real_cli_run(cmd, genv(g), s, png(s)) if s.get('ref_b64') else subprocess.run(cmd, env=genv(g), capture_output=True, text=True)"
        applied.append("cli")
    if http_ok:
        i = http_i[0]
        lines[i] = "def _http_gen_plain(g, s):"
        lines[ret_i[0] + 1:ret_i[0] + 1] = HTTP_WRAPPER
        applied.append("http")
    # helper goes in front of the first def that uses it
    first = min(i for i in (http_i[0] if http_ok else None, cli_i[0] if cli_ok else None) if i is not None)
    # for cli the anchor sits inside a function: put helpers before that function's def
    if cli_ok and not http_ok:
        j = cli_i[0]
        while j > 0 and not lines[j].startswith("def "):
            j -= 1
        first = j
    block = [MARK + " begin"] + helper.rstrip("\n").split("\n") + [MARK + " end"]
    lines[first:first] = block
    return "\n".join(lines), applied, skipped


def run(kernel_dir):
    meta = json.load(open(os.path.join(kernel_dir, "kernel-metadata.json")))
    code = os.path.join(kernel_dir, meta["code_file"])
    if not code.endswith(".py"):
        say("code file %s is not a .py script, notebook left UNCHANGED (no real-item reference)" % meta["code_file"])
        return
    src = open(code, encoding="utf-8").read()
    helper = open(os.path.join(HERE, "real_item_kernel_snippet.py"), encoding="utf-8").read()
    new, applied, skipped = patch_source(src, helper)
    for s in skipped:
        say("skipped:", s)
    if not applied:
        say("notebook left UNCHANGED (images are generated without the real-item reference)")
        return
    try:
        compile(new, code, "exec")
        ast.parse(new)
    except SyntaxError as e:
        say("patched source does not compile (%s): notebook left UNCHANGED" % e)
        return
    open(code, "w", encoding="utf-8").write(new)
    say("patched", meta["code_file"], "parts:", ",".join(applied))


if __name__ == "__main__":
    try:
        run(sys.argv[1] if len(sys.argv) > 1 else "k")
    except Exception as e:  # never break image generation
        say("failed, notebook left UNCHANGED:", repr(e)[:200])
    sys.exit(0)
