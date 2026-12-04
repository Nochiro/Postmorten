import os
import sys
import time
import requests
from flask import Flask, Response, jsonify, request, g
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from shared.logger import log, new_trace_id

app = Flask(__name__)

SERVICE_NAME = "checkout-svc"
CART_SVC_URL = os.environ.get("CART_SVC_URL", "http://localhost:5001")

REQUEST_COUNTER = Counter(
    "checkout_requests_total",
    "Total number of checkout service requests",
    ["endpoint", "http_status"],
)

REQUEST_DURATION = Histogram(
    "checkout_request_duration_seconds",
    "Request duration for checkout service requests",
    ["endpoint"],
)

CHECKOUT_CART_SVC_CALL_DURATION = Histogram(
    "checkout_cart_svc_call_duration_seconds",
    "Duration of outbound calls from checkout service to cart service",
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

@app.route("/checkout", methods=["POST"])
def checkout():
    trace_id = request.headers.get("X-Trace-Id", new_trace_id())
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
        return jsonify({"error": "could not reach cart service"}), 502
    finally:
        CHECKOUT_CART_SVC_CALL_DURATION.observe(time.time() - outbound_start)

    items = cart_data.get("items", [])
    if not items:
        log(SERVICE_NAME, "ERROR", "checkout attempted with empty cart", trace_id=trace_id)
        return jsonify({"error": "cart is empty"}), 400

    duration_ms = int((time.time() - start) * 1000)
    log(SERVICE_NAME, "INFO", f"order placed for {len(items)} item(s)", trace_id=trace_id, duration_ms=duration_ms, items=items)
    return jsonify({"status": "order placed", "items": items, "trace_id": trace_id})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5003)