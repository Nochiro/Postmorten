import os
import sys
import time
import requests
from flask import Flask, Response, jsonify, request, g
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from shared.logger import log, new_trace_id

app = Flask(__name__)

SERVICE_NAME = "frontend-svc"
CART_SVC_URL = os.environ.get("CART_SVC_URL", "http://localhost:5001")

REQUEST_COUNTER = Counter(
    "frontend_requests_total",
    "Total number of frontend service requests",
    ["endpoint", "http_status"],
)

REQUEST_DURATION = Histogram(
    "frontend_request_duration_seconds",
    "Request duration for frontend service requests",
    ["endpoint"],
)

FRONTEND_CART_SVC_CALL_DURATION = Histogram(
    "frontend_cart_svc_call_duration_seconds",
    "Duration of outbound calls from frontend service to cart service",
)


@app.before_request
def start_request_timer():
    g.request_start_time = time.time()


@app.after_request
def record_request_metrics(response):
    if request.endpoint == "metrics":
        return response

    endpoint = request.endpoint or request.path
    duration_seconds = time.time() - getattr(g, "request_start_time", time.time())

    REQUEST_COUNTER.labels(endpoint=endpoint, http_status=str(response.status_code)).inc()
    REQUEST_DURATION.labels(endpoint=endpoint).observe(duration_seconds)

    return response


@app.route("/metrics", methods=["GET"])
def metrics():
    return Response(generate_latest(), content_type=CONTENT_TYPE_LATEST)

@app.route("/", methods=["GET"])
def home():
    # frontend-svc is the entry point - always mints a fresh trace_id
    trace_id = new_trace_id()
    start = time.time()
    outbound_start = time.time()

    try:
        resp = requests.get(
            f"{CART_SVC_URL}/cart",
            headers={"X-Trace-Id": trace_id},
            timeout=2
        )
        resp.raise_for_status()
        cart_data = resp.json()
    except requests.exceptions.RequestException as e:
        duration_ms = int((time.time() - start) * 1000)
        log(SERVICE_NAME, "ERROR", f"failed to reach cart-svc: {str(e)}", trace_id=trace_id, duration_ms=duration_ms)
        return jsonify({"error": "could not load cart"}), 502
    finally:
        FRONTEND_CART_SVC_CALL_DURATION.observe(time.time() - outbound_start)

    items = cart_data.get("items", [])
    duration_ms = int((time.time() - start) * 1000)
    log(SERVICE_NAME, "INFO", "homepage served", trace_id=trace_id, duration_ms=duration_ms, item_count=len(items))
    return jsonify({"page": "home", "cart_items": items, "trace_id": trace_id})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)