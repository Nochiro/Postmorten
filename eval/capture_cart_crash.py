"""Opt-in live capture. Stops/restarts cart-svc; never invokes the graph or LLM."""
import argparse
import asyncio
import json
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from eval.evidence_capture import SERVICES, check_bundle, collect, write_json

ROOT = Path(__file__).resolve().parents[1]


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-service-restart", action="store_true", help="Explicitly authorize stopping/restarting the demo cart service")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--phase-seconds", type=int, default=30)
    args = parser.parse_args()
    if not args.allow_service_restart:
        parser.error("Live capture requires --allow-service-restart; this performs chaos.")
    if args.phase_seconds < 20:
        parser.error("Each phase must last at least 20 seconds for 5s scrapes / 15s query steps.")
    if args.output.exists():
        parser.error("Choose a new output directory; existing evidence is never overwritten.")
    # Require a clean empty cart: never clear or modify user data.
    cart = requests.get("http://localhost:5001/cart", timeout=3)
    cart.raise_for_status()
    if cart.json().get("items") != []:
        parser.error("Demo cart must already be empty; capture will not clear it.")
    requests.get("http://localhost:9090/-/ready", timeout=3).raise_for_status()
    args.output.mkdir(parents=True)
    traffic, transitions, commands = [], [], []
    stop = threading.Event()
    phase = "baseline"

    def command(action):
        record = {"action": action, "start": time.time()}
        commands.append(record)
        result = subprocess.run(["docker", "compose", action, "cart-svc"], cwd=ROOT, capture_output=True, text=True, timeout=60)
        record.update(end=time.time(), returncode=result.returncode, stdout=result.stdout, stderr=result.stderr)
        if result.returncode:
            raise RuntimeError(f"docker compose {action} failed: {result.stderr}")

    def sample():
        while not stop.is_set():
            for service, method, url in [("cart-svc", "get", "http://localhost:5001/cart"), ("frontend-svc", "get", "http://localhost:5000/"), ("checkout-svc", "post", "http://localhost:5003/checkout")]:
                row = {"service": service, "phase": phase, "start": time.time(), "status": None}
                try:
                    response = requests.request(method, url, timeout=3)
                    row.update(status=response.status_code, body=response.text)
                except requests.RequestException as exc:
                    row["error"] = str(exc)
                row["end"] = time.time()
                traffic.append(row)
            stop.wait(0.5)

    def mark(value):
        nonlocal phase
        phase = value
        transitions.append({"phase": value, "timestamp": time.time()})

    def wait_ready():
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            try:
                if requests.get("http://localhost:5001/cart", timeout=1).status_code == 200:
                    return
            except requests.RequestException:
                pass
            time.sleep(0.5)
        raise RuntimeError("cart-svc did not become ready after restart")

    started = time.time()
    worker = threading.Thread(target=sample)
    mark("baseline")
    worker.start()
    restart_needed = False
    try:
        time.sleep(args.phase_seconds)
        mark("stopping")
        restart_needed = True
        command("stop")
        mark("outage")
        time.sleep(args.phase_seconds)
        mark("starting")
        command("start")
        wait_ready()
        restart_needed = False
        mark("recovery")
        time.sleep(args.phase_seconds)
    finally:
        try:
            if restart_needed:
                command("start")
        finally:
            stop.set()
            worker.join(timeout=15)
            write_json(args.output / "capture_metadata.json", {"transitions": transitions, "commands": commands, "traffic": traffic})
    ended = time.time()
    state = {"incident_id": "capture", "trigger_reason": "Cart page failures reported", "affected_services": SERVICES, "start_time": iso(started), "end_time": iso(ended)}
    write_json(args.output / "ground_truth.json", {"expected_failure": "cart-svc intentionally stopped via Docker Compose, then restarted", "mechanism": "controlled service stop, not evidence of an application crash bug", "commands": commands, "transitions": transitions, "outage_bounds": "Use last successful / first failed and last failed / first recovered cart probes in capture_metadata.json; command times are not exact outage times."})
    collector = asyncio.run(collect(state))
    # Save before supplemental queries so collection survives a Prometheus error.
    write_json(args.output / "collector_raw.json", collector)
    def query(expression):
        try:
            response = requests.get("http://localhost:9090/api/v1/query_range", params={"query": expression, "start": started, "end": ended, "step": "5s"}, timeout=10)
            response.raise_for_status()
            return response.json()
        except Exception as exc:
            return {"error": str(exc)}
    bundle = {"kind": "live", "collector": collector, "model_visible_evidence": collector["collector_output"], "traffic": traffic, "supplemental": {"availability": query('up{job="cart-svc"}')}}
    write_json(args.output / "evidence.json", bundle)
    results = check_bundle(bundle)
    write_json(args.output / "checks.json", results)
    for status, message in results:
        print(f"{status}: {message}")
    return int(any(status == "FAIL" for status, _ in results))


if __name__ == "__main__":
    raise SystemExit(main())
