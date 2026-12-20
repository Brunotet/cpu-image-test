#!/usr/bin/env python3
"""Read-only: print the lines of the pulled Kaggle kernel that deal with reference
images / requests / commands, with secrets masked. Used to see the notebook code
without downloading it anywhere. Never writes anything."""
import json, os, re, sys

d = sys.argv[1]
meta = json.load(open(os.path.join(d, "kernel-metadata.json")))
src = open(os.path.join(d, meta["code_file"]), encoding="utf-8", errors="replace").read()
lines = src.split("\n")
if len(sys.argv) > 2 and re.fullmatch(r"\d+-\d+", sys.argv[2]):
    a, b = map(int, sys.argv[2].split("-"))
    mask0 = re.compile(r"(hf_[A-Za-z0-9]{10,}|[A-Za-z0-9+/=_-]{60,})")
    for i in range(a - 1, min(b, len(lines))):
        print("%4d| %s" % (i + 1, mask0.sub("<masked>", lines[i])[:300]))
    sys.exit(0)
print("code_file", meta["code_file"], "lines", len(lines), "bytes", len(src))
pat = re.compile(r"ref|edit|-r\b|init_image|image|payload|requests\.|urlopen|json=|subprocess|Popen|cmd\b|SHOTS|def |sd-server|sd-cli|/v1/|sdapi", re.I)
mask = re.compile(r"(hf_[A-Za-z0-9]{10,}|[A-Za-z0-9+/=_-]{60,}|(?i:token|secret|password|key)\s*[=:]\s*\S+)")
keep = set()
for i, l in enumerate(lines):
    if pat.search(l):
        keep.update(range(max(0, i - 1), min(len(lines), i + 2)))
last = -2
for i in sorted(keep):
    if i != last + 1:
        print("...")
    print("%4d| %s" % (i + 1, mask.sub("<masked>", lines[i])[:240]))
    last = i
