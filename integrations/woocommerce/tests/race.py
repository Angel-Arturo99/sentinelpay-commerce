"""Run against a local install and running mock. SP_WP/SP_SETTLE are JSON argv lists."""
import concurrent.futures
import hashlib
import hmac
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request

wp = json.loads(os.environ.get("SP_WP", '["docker","compose","run","--rm","-T","cli"]'))
settle = json.loads(os.environ.get("SP_SETTLE", '["docker","compose","exec","-T","mock","python","/lab/mock.py","--paid"]'))
worker = os.environ.get("SP_WORKER", "/project/tests/worker.php")

def run(*args):
    result = subprocess.run(wp + ["eval-file", worker, *args], text=True, capture_output=True)
    match = re.search(r"^SP_RESULT=(\S+)$", result.stdout, re.M)
    if result.returncode or not match:
        raise RuntimeError(result.stdout + result.stderr)
    return match[1]

def parallel(op, order):
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        return list(pool.map(lambda _: run(op, order), range(2)))

order = run("new")
pids = parallel("checkout", order)
assert pids[0] == pids[1] and pids[0].startswith("mock_"), pids
subprocess.run(settle + [pids[0]], check=True)
assert parallel("notify", order) == ["200", "200"]
assert run("verify", order, pids[0]) == "ok"
print("PASS two checkout workers, same mock payment; two callbacks, one WooCommerce completion")

def deliver(timestamp, mode="sandbox"):
    event = {"event_id":"http_" + order, "order_id":order, "merchant_id":"store_demo",
             "amount_cents":12345, "mode":"sandbox", "currency":"MXN",
             "payment_id":pids[0], "status":"paid"}
    raw = json.dumps(event).encode()
    signature = hmac.new(b"local-fixture-only-not-for-any-merchant",
                         timestamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
    # Restrict the fixture credential and callback to the disposable loopback site.
    request = urllib.request.Request("http://127.0.0.1:18967/?rest_route=/sentinelpay/v1/callback/" + mode,
        data=raw, headers={"Content-Type":"application/json", "X-SP-Time":timestamp, "X-SP-Signature":signature})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        with exc:
            return exc.code

now = int(time.time())
assert deliver(str(now - 360)) == 401
assert deliver(str(now), "production") == 401
assert deliver(str(now)) == 200
assert run("verify", order, pids[0]) == "ok"
print("PASS HTTP callback, stale rejection and sandbox/production isolation")
