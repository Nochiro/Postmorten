import os
import sys
import time
from flask import Flask, Response, jsonify, request, g
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

# so we can import our shared logger from ../shared/logger.py
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from shared.logger import log, new_trace_id

app = Flask(__name__)

SERVICE_NAME = "cart-svc"
SLOW_MODE = os.environ.get("SLOW_MODE", "false").lower() == "true"

REQUEST_COUNTER = Counter(
    "cart_requests_total",
    "Total number of cart service requests",
    ["endpoint", "http_status"],
)

REQUEST_DURATION = Histogram(
    "cart_request_duration_seconds",
    "Request duration for cart service requests",
    ["endpoint"],
)

# in-memory cart, just a list of item names - resets whenever the service restarts
cart = []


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

@app.route("/cart", methods=["GET"])
def get_cart():
    trace_id = request.headers.get("X-Trace-Id", new_trace_id())
    start = time.time()

    if SLOW_MODE:
        time.sleep(3)  # simulate a degraded dependency

    duration_ms = int((time.time() - start) * 1000)
    log(SERVICE_NAME, "INFO", "GET /cart served", trace_id=trace_id, duration_ms=duration_ms, item_count=len(cart))
    return jsonify({"items": cart, "trace_id": trace_id})

@app.route("/cart/add", methods=["POST"])
def add_item():
    trace_id = request.headers.get("X-Trace-Id", new_trace_id())
    data = request.get_json(force=True)
    item = data.get("item")

    if not item:
        log(SERVICE_NAME, "ERROR", "POST /cart/add missing item field", trace_id=trace_id)
        return jsonify({"error": "item is required"}), 400

    cart.append(item)
    log(SERVICE_NAME, "INFO", f"item added: {item}", trace_id=trace_id, cart_size=len(cart))
    return jsonify({"items": cart, "trace_id": trace_id})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5001)