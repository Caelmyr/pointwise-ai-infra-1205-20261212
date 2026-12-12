"""Standard-library coating diagnosis API."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from urllib.parse import urlparse


ROUTES = (
    ("GET", "/healthz"),
    ("GET", "/routes"),
    ("GET", "/v1/config"),
    ("POST", "/v1/configure"),
    ("POST", "/v1/observations"),
    ("GET", "/v1/diagnosis"),
    ("POST", "/v1/batches/{id}/decide"),
    ("GET", "/v1/decisions"),
    ("POST", "/v1/claims"),
    ("GET", "/v1/audit"),
    ("GET", "/v1/snapshot"),
    ("GET", "/v1/quarantine/policy"),
    ("GET", "/v1/quarantine/orders"),
    ("POST", "/v1/quarantine/orders"),
    ("POST", "/v1/quarantine/orders/{id}/revise"),
    ("POST", "/v1/quarantine/orders/{id}/close"),
)


def handler_for(workbench):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            return

        def reply(self, code, payload):
            body = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def payload(self):
            length = int(self.headers.get("Content-Length", "0"))
            if length > 1_048_576:
                raise ValueError("body too large")
            value = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(value, dict):
                raise ValueError("request must be an object")
            return value

        def do_GET(self):
            path = urlparse(self.path).path
            try:
                if path == "/healthz":
                    return self.reply(200, {"status": "ok"})
                if path == "/routes":
                    return self.reply(200, {"routes": [
                        {"method": method, "path": route} for method, route in ROUTES
                    ]})
                if path == "/v1/config":
                    with workbench.lock:
                        return self.reply(200, {"history": workbench.history()})
                if path == "/v1/diagnosis":
                    return self.reply(200, workbench.diagnose())
                if path == "/v1/decisions":
                    with workbench.lock:
                        return self.reply(200, {"items": workbench.decisions()})
                if path == "/v1/audit":
                    return self.reply(200, workbench.audit())
                if path == "/v1/snapshot":
                    with workbench.lock:
                        return self.reply(200, workbench.snapshot())
                if path == "/v1/quarantine/policy":
                    with workbench.lock:
                        return self.reply(200, workbench.quarantine_policy())
                if path == "/v1/quarantine/orders":
                    with workbench.lock:
                        return self.reply(200, {"items": workbench.quarantine_orders()})
                return self.reply(404, {"error": "not found"})
            except Exception as error:
                return self.reply(400, {
                    "error": str(error),
                    "reason": getattr(error, "reason", "bad-request"),
                })

        def do_POST(self):
            path = urlparse(self.path).path
            try:
                data = self.payload()
                if path == "/v1/configure":
                    result = workbench.configure(
                        data["recipe_version"],
                        data.get("gauge_limit", "2"),
                        data.get("slope_limit", "2"),
                        data.get("material_limit", "2"),
                    )
                elif path == "/v1/observations":
                    result = workbench.ingest(data["observations"])
                elif path.startswith("/v1/batches/") and path.endswith("/decide"):
                    batch_id = path.split("/")[3]
                    result = workbench.decide_batch(batch_id)
                elif path == "/v1/claims":
                    result = workbench.claim(data)
                elif path == "/v1/quarantine/orders":
                    result = workbench.open_quarantine(
                        data["lot_id"], data.get("note", "")
                    )
                elif (
                    path.startswith("/v1/quarantine/orders/")
                    and path.endswith("/revise")
                ):
                    order_id = path.split("/")[4]
                    result = workbench.revise_quarantine(
                        data["lot_id"], data.get("note", "")
                    )
                    if result["order"]["order_id"] != order_id:
                        return self.reply(400, {
                            "error": "order id does not match lot",
                            "reason": "identity-mismatch",
                        })
                elif (
                    path.startswith("/v1/quarantine/orders/")
                    and path.endswith("/close")
                ):
                    order_id = path.split("/")[4]
                    result = workbench.close_quarantine(
                        data["lot_id"], data.get("note", "")
                    )
                    if result["order"]["order_id"] != order_id:
                        return self.reply(400, {
                            "error": "order id does not match lot",
                            "reason": "identity-mismatch",
                        })
                else:
                    return self.reply(404, {"error": "not found"})
                return self.reply(200, result)
            except Exception as error:
                return self.reply(400, {
                    "error": str(error),
                    "reason": getattr(error, "reason", "bad-request"),
                })

    return Handler


def serve(workbench, host="127.0.0.1", port=24423):
    server = ThreadingHTTPServer((host, port), handler_for(workbench))
    try:
        server.serve_forever()
    finally:
        server.server_close()

