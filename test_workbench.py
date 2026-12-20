import base64
import json
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from server import Server, Store, discover

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
class HTTPTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name)/"test.db")
        def report(data):
            if not data["text"]: raise ValueError("Add text.")
            return {"length":len(data["text"]),"values":[4,9]}
        self.server = Server(("127.0.0.1",0), {"test-tool":({"title":"Test","slug":"test-tool"}, report)}, self.store)
        self.thread = threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, path, body=None, method="GET", headers=None):
        content = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request("http://"+self.server.host_header+path,data=content,method=method,
            headers=headers if headers is not None else {"Content-Type":"application/json","X-Workbench":"local"})
        try:
            with OPENER.open(req, timeout=5) as r: return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            with e: return e.code, json.load(e)

    def test_run_history_and_events(self):
        status, report = self.request("/api/run/test-tool", {"text":"record"}, "POST")
        self.assertEqual(status,200)
        self.assertEqual(report["result"]["length"],6)
        _, history=self.request("/api/history")
        self.assertEqual(history[0]["saved"],0)
        _, events=self.request("/api/events?after=0")
        self.assertEqual(events[0]["id"],report["id"])
        self.assertEqual(self.request("/api/history/1")[0],404)
        self.assertEqual(self.request("/api/history/1",method="DELETE"),(200,{"deleted":True}))

    def test_opt_in_report_and_validation(self):
        self.assertEqual(self.request("/api/run/test-tool", {"text":""}, "POST")[0],422)
        self.assertEqual(self.request("/api/run/test-tool", {"files":[{"name":"a","base64":"!"}]}, "POST")[0],400)
        self.assertEqual(self.request("/api/run/test-tool", {"text":"record","files":[{"name":"a","base64":base64.b64encode(b"abc").decode()}],"save":True}, "POST")[0],200)
        self.assertEqual(self.request("/api/history/1"),(200,{"length":6,"values":[4,9]}))

    def test_cross_site_blocks_and_app_registry(self):
        self.assertEqual(self.request("/api/run/test-tool", {"text":"x"}, "POST",
          {"Content-Type":"application/json","Origin":"https://example.invalid","X-Workbench":"local"})[0],403)
        self.assertEqual(self.request("/api/apps",headers={"Host":"example.invalid"})[0],403)
        self.assertEqual(self.request("/api/apps")[1][0]["slug"], "test-tool")

class RegistryTest(unittest.TestCase):
    def test_single_app_has_an_attributed_source(self):
        apps=discover()
        self.assertEqual(list(apps),['s3-event-reconciler'])
        self.assertRegex(next(iter(apps.values()))[0]["source"],r"^https://devpost\.com/software/[a-z0-9-]+$")

if __name__=="__main__": unittest.main()
