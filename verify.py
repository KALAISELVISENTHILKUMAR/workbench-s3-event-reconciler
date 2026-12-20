"""Verify platform HTTP behavior and the project test suite."""
import os
from pathlib import Path
import re
import subprocess
import sys

root=Path(__file__).resolve().parent
labs=sorted(p.parent for p in (root/"projects").glob("*/*/lab.py"))
if len(labs)!=1:
    print(f"Expected one app; found {len(labs)}.",file=sys.stderr)
    raise SystemExit(1)
passed=failed=0
for folder in [root,*labs]:
    run=subprocess.run([sys.executable,"-m","unittest","discover","-v"],cwd=folder,
        env={**os.environ,"PYTHONDONTWRITEBYTECODE":"1","PYTHONUTF8":"1"},
        capture_output=True,text=True,timeout=50)
    match=re.search(r"Ran (\d+) tests?",run.stderr)
    count=int(match[1]) if match else 0
    failed+=int(run.returncode!=0 or count==0)
    if run.returncode or not count: print(run.stdout+run.stderr)
    else: passed+=count
    print(f"{'FAIL' if run.returncode or not count else 'PASS'} {folder.relative_to(root)} ({count} tests)",flush=True)
print(f"{passed} passing tests; {failed} failing suites.")
raise SystemExit(bool(failed))
