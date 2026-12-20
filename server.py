"""Local-first workbench for defensive systems engineering."""
from __future__ import annotations

import argparse
import base64
from contextlib import contextmanager
from datetime import datetime, timezone
import importlib.util
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import math
from pathlib import Path
import re
import sqlite3
import sys
import threading
import time
from urllib.parse import parse_qs, urlsplit
import webbrowser

ROOT = Path(__file__).resolve().parent
CATEGORIES = ("cybersecurity", "reverse-engineering", "devsecops", "networking", "cloud-computing")
MAX_REQUEST = 8 * 1024 * 1024
MAX_FILE = 5 * 1024 * 1024
MAX_RESULT = 6 * 1024 * 1024
ASSETS = {"/": ("index.html", "text/html; charset=utf-8"), "/ui.js": ("ui.js", "application/javascript; charset=utf-8"), "/style.css": ("style.css", "text/css; charset=utf-8")}
APP_NAME = re.compile(r"^[a-z][a-z0-9-]{1,70}$")

def serialize(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")

def no_constant(_):
    raise ValueError("NaN and Infinity aren't valid JSON values.")

def decode(raw):
    return json.loads(raw, parse_constant=no_constant)

def discover(root=ROOT):
    projects = {}
    for category in CATEGORIES:
        for p in sorted((root / "projects" / category).glob("*/lab.py")):
            slug = p.parent.name
            if not APP_NAME.fullmatch(slug) or slug in projects:
                raise ValueError(f"Invalid or duplicate app name: {slug}")
            spec = importlib.util.spec_from_file_location("workbench_" + slug.replace("-", "_"), p)
            module = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = module
            spec.loader.exec_module(module)
            info = module.INFO
            if not all(isinstance(info.get(f), str) and info[f] for f in ("title", "description", "input_help", "source")) or not callable(module.run):
                raise ValueError(f"Incomplete app configuration: {slug}")
            projects[slug] = (dict(info, slug=slug, category=category), module.run)
    return projects

class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.changed = threading.Condition()
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("""CREATE TABLE IF NOT EXISTS runs(
                id INTEGER PRIMARY KEY AUTOINCREMENT, app TEXT NOT NULL, at TEXT NOT NULL,
                duration_ms INTEGER NOT NULL, output BLOB)""")
    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.path, timeout=8)
        try:
            conn.row_factory = sqlite3.Row
            with conn:
                yield conn
        finally:
            conn.close()
    def add(self, app, duration_ms, result):
        with self.changed, self.connect() as conn:
            cur = conn.execute("INSERT INTO runs(app,at,duration_ms,output) VALUES(?,?,?,?)",
                (app, datetime.now(timezone.utc).isoformat(timespec="seconds"), duration_ms, result))
            ident = cur.lastrowid
            # Keep metadata for the most recent 1,000 runs and at most 30 optional results.
            conn.execute("DELETE FROM runs WHERE id <= ?", (ident-1000,))
            conn.execute("UPDATE runs SET output=NULL WHERE output IS NOT NULL AND id NOT IN (SELECT id FROM runs WHERE output IS NOT NULL ORDER BY id DESC LIMIT 30)")
            conn.commit()
            self.changed.notify_all()
            return ident
    def history(self, since=None):
        with self.connect() as conn:
            if since is None:
                rows = conn.execute("SELECT id,app,at,duration_ms,output IS NOT NULL AS saved FROM runs ORDER BY id DESC LIMIT 100").fetchall()
            else:
                rows = conn.execute("SELECT id,app,at,duration_ms,output IS NOT NULL AS saved FROM runs WHERE id > ? ORDER BY id LIMIT 100", (since,)).fetchall()
        return [dict(row) for row in rows]
    def await_history(self, since):
        with self.changed:
            rows = self.history(since)
            if not rows:
                self.changed.wait(timeout=12)
                rows = self.history(since)
            return rows
    def get(self, ident):
        with self.connect() as conn:
            row = conn.execute("SELECT output FROM runs WHERE id=?", (ident,)).fetchone()
        return decode(row["output"]) if row and row["output"] is not None else None
    def delete(self, ident):
        with self.connect() as conn:
            return conn.execute("DELETE FROM runs WHERE id=?", (ident,)).rowcount == 1

def payload_from(body):
    if not isinstance(body, dict):
        raise ValueError("Supply a JSON object.")
    payload = {k: body.get(k, v) for k,v in (("text", ""),("files", []),("options", {}))}
    if not isinstance(payload["text"], str) or not isinstance(payload["files"], list) or not isinstance(payload["options"], dict):
        raise ValueError("Expected text, a files array, and an options object.")
    if len(payload["files"]) > 8:
        raise ValueError("Upload at most eight files.")
    for f in payload["files"]:
        if not isinstance(f, dict) or not isinstance(f.get("name"), str) or not 1 <= len(f["name"]) <= 200 or not isinstance(f.get("base64"), str):
            raise ValueError("Each uploaded file needs a name and Base64 content.")
        if len(f["base64"]) > ((MAX_FILE + 2)//3)*4 or len(base64.b64decode(f["base64"], validate=True)) > MAX_FILE:
            raise ValueError("Each decoded file must be 5 MiB or less.")
    if body.get("save", False) not in (True, False) or type(body.get("save", False)) is not bool:
        raise ValueError("save must be true or false.")
    return payload

class Server(ThreadingHTTPServer):
    daemon_threads = True
    def __init__(self, address, projects, store):
        super().__init__(address, Handler)
        self.projects, self.store = projects, store
        self.active = threading.BoundedSemaphore(6)
        self.waiters = threading.BoundedSemaphore(8)
        self.host_header = f"127.0.0.1:{self.server_port}"

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"
    def setup(self):
        super().setup()
        self.connection.settimeout(15)
    def log_message(self, fmt, *args):
        pass  # Do not log raw request paths or user-provided data.
    def send_data(self, status, raw, content_type):
        self.send_response(status)
        for key, value in {
            "Content-Type": content_type, "Content-Length": str(len(raw)), "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
            "Cross-Origin-Resource-Policy": "same-origin",
            "Content-Security-Policy": "default-src 'self'; style-src 'self'; script-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
        }.items():
            self.send_header(key, value)
        self.end_headers()
        try:
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError):
            pass
    def json(self, status, value): self.send_data(status, serialize(value), "application/json; charset=utf-8")
    def guard(self, mutating=False):
        if self.headers.get("Host") != self.server.host_header:
            self.json(403, {"error":"Open the exact localhost URL printed by the server."})
            return False
        if mutating and (self.headers.get("Origin") not in (None, "http://" + self.server.host_header) or self.headers.get("X-Workbench") != "local"):
            self.json(403, {"error":"Only the local workbench may submit this request."})
            return False
        return True
    def do_GET(self):
        if not self.guard(): return
        url = urlsplit(self.path)
        if url.path in ASSETS:
            name, mime = ASSETS[url.path]
            self.send_data(200, (ROOT / "web" / name).read_bytes(), mime)
        elif url.path == "/api/apps":
            self.json(200, [v[0] for v in self.server.projects.values()])
        elif url.path == "/api/history":
            self.json(200, self.server.store.history())
        elif url.path == "/api/events":
            try:
                since = int(parse_qs(url.query).get("after", ["0"])[0])
                if not 0 <= since < 2**62: raise ValueError
            except ValueError:
                return self.json(400, {"error":"Provide a valid run cursor."})
            if not self.server.waiters.acquire(blocking=False):
                return self.json(503, {"error":"Too many open event streams."})
            try:
                self.json(200, self.server.store.await_history(since))
            finally:
                self.server.waiters.release()
        elif (m := re.fullmatch(r"/api/history/([0-9]{1,18})", url.path)):
            result = self.server.store.get(int(m[1]))
            self.json(200, result) if result is not None else self.json(404, {"error":"No saved output for this run."})
        else:
            self.json(404, {"error":"Not found."})
    def do_DELETE(self):
        if not self.guard(True): return
        m = re.fullmatch(r"/api/history/([0-9]{1,18})", urlsplit(self.path).path)
        if not m: return self.json(404, {"error":"Not found."})
        self.json(200, {"deleted":self.server.store.delete(int(m[1]))})
    def do_POST(self):
        if not self.guard(True): return
        m = re.fullmatch(r"/api/run/([a-z][a-z0-9-]{1,70})", urlsplit(self.path).path)
        if not m or m[1] not in self.server.projects:
            return self.json(404, {"error":"Project not found."})
        if self.headers.get_content_type() != "application/json":
            return self.json(415, {"error":"Use Content-Type: application/json."})
        try:
            size = int(self.headers.get("Content-Length", "-1"))
        except ValueError:
            return self.json(400, {"error":"Invalid request length."})
        if not 0 < size <= MAX_REQUEST:
            return self.json(413, {"error":"Request must be between 1 byte and 8 MiB."})
        if not self.server.active.acquire(blocking=False):
            return self.json(503, {"error":"Workbench is busy. Try again shortly."})
        try:
            try:
                body = decode(self.rfile.read(size))
                payload = payload_from(body)
            except (ValueError, RecursionError, TimeoutError):
                return self.json(400, {"error":"Invalid or oversized JSON input. Check the input and file limits."})
            started = time.perf_counter()
            try:
                result = self.server.projects[m[1]][1](payload)
                if not isinstance(result, dict):
                    raise TypeError("Plugin result must be a dictionary")
                encoded = serialize(result)
                if len(encoded) > MAX_RESULT:
                    return self.json(413, {"error":"Result is too large; narrow the input."})
            except ValueError as exc:
                msg = str(exc)
                if type(exc) is not ValueError or not msg or len(msg) > 240:
                    msg = "The project could not read the input. Check its documented format."
                return self.json(422, {"error":msg})
            except (TypeError, KeyError, IndexError, AttributeError, OverflowError, RecursionError):
                return self.json(422, {"error":"The input does not match the project's documented format."})
            except Exception:
                return self.json(500, {"error":"This run did not complete. No input was saved."})
            elapsed = round((time.perf_counter() - started) * 1000)
            ident = self.server.store.add(m[1], elapsed, encoded if body.get("save", False) else None)
            self.json(200, {"id":ident,"duration_ms":elapsed,"result":result})
        finally:
            self.server.active.release()

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8784)
    parser.add_argument("--data", type=Path, default=Path.home()/".systems-workbench"/"s3-event-reconciler"/"history.sqlite3")
    parser.add_argument("--app", help="Open a particular project directly.")
    parser.add_argument("--no-open", action="store_true")
    args = parser.parse_args()
    projects = discover()
    if args.app and args.app not in projects: parser.error("Unknown app; use a project folder name.")
    if not 0 <= args.port <= 65535: parser.error("Port must be 0 through 65535.")
    try:
        server = Server(("127.0.0.1", args.port), projects, Store(args.data))
    except OSError as exc:
        parser.error(f"Can't start the workbench: {exc}. Try --port 0.")
    url = f"http://{server.host_header}/#{args.app or 's3-event-reconciler'}"
    print(f"{len(projects)} apps ready at {url}", flush=True)
    if not args.no_open: webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()

if __name__ == "__main__":
    main()
