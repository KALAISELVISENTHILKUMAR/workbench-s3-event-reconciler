"""Submit an explicitly selected local file after each completed write."""
from __future__ import annotations

import argparse
import base64
import json
from pathlib import Path
import re
import time
import urllib.error
import urllib.request

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
CAP = 5 * 1024 * 1024

def submit(port, app, path, options, save):
    with path.open("rb") as stream:
        raw = stream.read(CAP + 1)
    if len(raw) > CAP:
        raise ValueError("File exceeds 5 MiB; rotate or split your export.")
    payload = {"files":[{"name":path.name,"base64":base64.b64encode(raw).decode("ascii")}],"options":options,"save":save}
    request = urllib.request.Request(f"http://127.0.0.1:{port}/api/run/{app}", data=json.dumps(payload).encode(),
        headers={"Content-Type":"application/json","X-Workbench":"local"}, method="POST")
    try:
        with OPENER.open(request, timeout=15) as response:
            obj = json.load(response)
            print(f"Run {obj['id']} complete ({obj['duration_ms']} ms)", flush=True)
            return True
    except urllib.error.HTTPError as exc:
        print(f"Run rejected (HTTP {exc.code}). Check file type and settings in the workbench.", flush=True)
        return None if exc.code not in (500, 503) else False

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("app"); p.add_argument("file",type=Path)
    p.add_argument("--port",type=int,default=8784)
    p.add_argument("--interval",type=float,default=1.0)
    p.add_argument("--options",default="{}")
    p.add_argument("--save",action="store_true",help="Keep results in local history, not just run metadata.")
    p.add_argument("--once",action="store_true")
    a=p.parse_args()
    if not re.fullmatch("[a-z][a-z0-9-]{1,70}",a.app): p.error("Use a project folder name.")
    if not 1 <= a.port <= 65535 or not 0.25 <= a.interval <= 120: p.error("Invalid port or interval.")
    try:
        options=json.loads(a.options)
    except ValueError: p.error("Options must be valid JSON.")
    if not isinstance(options,dict): p.error("Options must be a JSON object.")
    last=previous=None
    try:
        while True:
            try:
                st=a.file.stat()
                if not a.file.is_file(): raise ValueError("Select a regular file.")
                current=(st.st_size,st.st_mtime_ns)
                if (a.once or current == previous) and current != last:
                    outcome=submit(a.port,a.app,a.file,options,a.save)
                    if a.once: return 0 if outcome is True else 1
                    if outcome is not False: last=current
                previous=current
                if a.once: return 0 if last == current else 1
            except (OSError,ValueError) as e:
                print(f"Could not submit file: {e}",flush=True)
                if a.once: return 1
            time.sleep(a.interval)
    except KeyboardInterrupt:
        return 0

if __name__=="__main__":
    raise SystemExit(main())
