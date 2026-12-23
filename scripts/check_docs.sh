#!/usr/bin/env bash
# Check that every doc path named in current docs, Python and shell files exists.
#   scripts/check_docs.sh         fail (exit 1) on a reference to a missing .md file
#   scripts/check_docs.sh --fps   also list "90 fps" lines in current docs (report only)
# Resolved from the file's folder, its parent, the repo root or docs/.
# Frozen docs (docs/history/, docs/superpowers/{plans,specs,checkpoints}/) are skipped:
# they are records and may name files that have since moved.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
python3 - "$@" <<'EOF'
import os, re, subprocess, sys

FROZEN = ("docs/history/", "docs/superpowers/plans/", "docs/superpowers/specs/",
          "docs/superpowers/checkpoints/", "recordings/")
files = [f for f in subprocess.run(["git", "ls-files", "*.md", "*.py", "*.sh"],
                                   capture_output=True, text=True, check=True).stdout.split()
         if not f.startswith(FROZEN) and os.path.exists(f) and f != "scripts/check_docs.sh"]
GENERATED = {"report.md", "seed_check.md"}  # outputs written by tools, not docs
ref = re.compile(r"(?<![\w/.:-])((?:\.{1,2}/)?[\w.-]+(?:/[\w.-]+)*\.md)\b")
bad = []
for f in files:
    d = os.path.dirname(f)
    for n, line in enumerate(open(f, errors="replace"), 1):
        for m in ref.finditer(line):
            p = m.group(1)
            if p in GENERATED:
                continue
            if "://" in line[max(0, m.start() - 60):m.start()]:
                continue  # part of a URL
            if any(os.path.exists(os.path.normpath(os.path.join(base, p)))
                   for base in (d, os.path.dirname(d), ".", "docs")):
                continue
            bad.append(f"{f}:{n}: {p}")
for b in bad:
    print("MISSING", b)

if "--fps" in sys.argv:
    fps = re.compile(r"90 ?fps", re.I)
    for f in files:
        if not f.endswith(".md") or f.endswith("TRAINING_BEST_PRACTICES.md"):
            continue
        for n, line in enumerate(open(f, errors="replace"), 1):
            if fps.search(line):
                print(f"FPS {f}:{n}: {line.strip()[:120]}")

print(f"checked {len(files)} files, {len(bad)} missing doc references")
sys.exit(1 if bad else 0)
EOF
