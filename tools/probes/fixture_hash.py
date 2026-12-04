"""One hash over every fixture design's .CDX1 + .log (recommended answers): proves a refactor changed no output.

Run: PYTHONPATH=. .venv/Scripts/python tools/probes/fixture_hash.py tests/fixtures 2>/dev/null | tail -1
Expected on 12-03 (latest): "18 daad37242b6bca148ff6833b244be0999e920443a2707d1f0c69a4159cf14e9d" (fin-onto-tube
question logged for Pods--airframes' Cockpit fins on the nose cone: CDX1 identical; before that 04cb3b85...: motor-cluster
warning added to the logs, as OpenRocket 26.11's export: CDX1 identical; before that c6b54af5...: fin-shape tip-chord
choice logged for freeform / elliptical fins: CDX1 identical; before that 5262f209...: simulation pick asked
before the nozzle: CDX1 identical, log CHOICES reordered; earlier 12-02: 8f4c1713...; 12-01: 6092a4f5...; the audit M1
fin-count fix changed one log line, CDX1 identical). A change is only
allowed when the output is meant to change (a bug fix or a user-approved default); then record the new hash.
"""
import glob
import hashlib
import sys

from or2ras import convert_file
from or2ras.convlog import render_log
from or2ras.decisions import Resolver
from or2ras.issues import IssueLog

h = hashlib.sha256()
files = sorted(glob.glob(sys.argv[1] + "/**/*.ork", recursive=True))
for f in files:
    try:
        r = convert_file(f, Resolver("recommended"), IssueLog())
        h.update(r.xml.encode())
        h.update(render_log("a", "b", r.issues, r.decisions, r.mapping, r.config).encode())
    except Exception as e:  # a design that fails must fail the same way
        h.update(repr(e).encode())
print(len(files), h.hexdigest())
