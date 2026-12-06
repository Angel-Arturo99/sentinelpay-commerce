"""Exercise the standalone contract double over loopback using temporary storage."""
import concurrent.futures
import importlib.util
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

root = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("sentinel_mock", root / "dev/mock.py")
mock = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mock)

class Contract(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        mock.DB = str(Path(self.temp.name) / "test.sqlite")
        mock.initialize()
        self.server = mock.ThreadingHTTPServer(("127.0.0.1", 0), mock.Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()
        self.temp.cleanup()

    def call(self, path, data=None, **headers):
        base = "http://127.0.0.1:" + str(self.server.server_port)
        req = urllib.request.Request(base + path, data=None if data is None else json.dumps(data).encode(),
            headers={"Authorization":"Bearer local-sandbox-only", "Idempotency-Key":"a9fa61ba-56f4-44f1-b721-adfae65fc442", **headers})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.load(e)

    def test_create_read_redeem(self):
        path = "/v1/payments"
        request = json.loads((root / "tests/fixtures/create.json").read_text())
        self.assertEqual(self.call(path, request, Authorization="wrong")[0], 401)
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: self.call(path, request), range(2)))
        self.assertEqual(results[0], results[1])
        code, data = results[0]
        self.assertEqual(code, 200)
        self.assertEqual(self.call(path + "/" + data["payment_id"])[1], data)
        self.assertEqual(self.call(path, dict(request, amount_cents=1))[0], 409)
        self.assertEqual(self.call(path, dict(request, mode="production"))[0], 422)
        redeem = "/v1/fulfillment/redeem"
        payload = {"payment_id": data["payment_id"], "token":"local-demo-pickup"}
        staff = {"X-Staff-Token":"local-demo-staff"}
        self.assertEqual(self.call(redeem, payload)[0], 403)
        self.assertEqual(self.call(redeem, payload, **staff)[0], 409)
        with mock.connect() as db:
            db.execute("UPDATE payments SET status='paid' WHERE id=?", (data["payment_id"],))
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            codes = list(pool.map(lambda _: self.call(redeem, payload, **staff)[0], range(2)))
        self.assertEqual(sorted(codes), [200, 409])

if __name__ == "__main__":
    unittest.main(verbosity=2)
