"""Bounded stop/start experiment on the existing recovery project only; no LLM calls."""
import argparse
import asyncio
import fcntl
import hashlib
import json
import shutil
import sqlite3
import subprocess
import threading
import time
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

import requests
from eval.evidence_capture import SERVICES, collect, write_json

ROOT = Path(__file__).resolve().parents[1]
PROJECT = "postmortem-copilot-recovery-20261115"
LEGACY_SHA256 = "379a05d59047c607e340826a755758f77f8fb0209c7c198cfce1d9bbd7cbea7c"


def iso(value):
    return datetime.fromtimestamp(value, timezone.utc).isoformat()


def database_health():
    legacy = hashlib.sha256((ROOT / "demo-services/shared_logs.db").read_bytes()).hexdigest()
    if legacy != LEGACY_SHA256:
        raise RuntimeError("Legacy DB hash does not match preserved evidence")
    uri = (ROOT / "demo-services/log-data/shared_logs.db").as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=.1)) as conn:
        result = conn.execute("PRAGMA integrity_check").fetchall()
    if result != [("ok",)]:
        raise RuntimeError(f"Fresh database integrity failure: {result}")
    return {"fresh_integrity_check": "ok", "legacy_sha256": legacy}


def outage_bounds(traffic):
    probes = sorted((r for r in traffic if r["service"] == "cart-svc"), key=lambda r: r["start"])
    failed = [r for r in probes if r["status"] is None]
    if not failed:
        return {"error": "No cart outage observed"}
    first, last = failed[0], failed[-1]
    before = [r for r in probes if r["status"] == 200 and r["end"] <= first["start"]]
    after = [r for r in probes if r["status"] == 200 and r["start"] >= last["end"]]
    if not before or not after:
        return {"error": "Missing baseline or recovered cart probe"}
    return {"last_success_before": before[-1], "first_failure": first,
            "last_failure": last, "first_success_after": after[0],
            "duration_lower_bound_seconds": max(0, last["start"] - first["end"]),
            "duration_upper_bound_seconds": after[0]["end"] - before[-1]["start"],
            "precision": "Probe observations bound availability; orchestration times are separate."}


def run_capture(output, phase_seconds=30):
    if not 20 <= phase_seconds <= 60:
        raise ValueError("Use 20-60 second phases")
    output = Path(output)
    if output.exists():
        raise ValueError("Existing captures are never overwritten")
    lock = open("/tmp/postmortem-copilot-recovery-incident.lock", "a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        return _capture(output, phase_seconds)
    finally:
        lock.close()


def _capture(output, phase_seconds):
    def inspect():
        names = [f"{PROJECT}-{s}-1" for s in [*SERVICES, "prometheus", "grafana"]]
        result = subprocess.run(["docker", "inspect", *names], capture_output=True, text=True,
                                timeout=15, check=True, cwd=ROOT)
        return json.loads(result.stdout)

    before = inspect()
    if not all(c["State"]["Running"] for c in before):
        raise RuntimeError("All five recovery containers must already be running")
    health = database_health()
    for url in ["http://localhost:5000/", "http://localhost:5003/metrics",
                "http://localhost:9090/-/ready", "http://localhost:3000/api/health"]:
        requests.get(url, timeout=3).raise_for_status()
    cart_response = requests.get("http://localhost:5001/cart", timeout=3)
    cart_response.raise_for_status()
    cart_items = cart_response.json()["items"]
    if not isinstance(cart_items, list) or len(cart_items) > 20:
        raise RuntimeError("Refusing to reset a cart with more than 20 items")
    output.mkdir(parents=True, exist_ok=False)
    write_json(output / "preflight.json", {"health": health, "containers": before,
               "cart_items": cart_items, "project": PROJECT,
               "sampling":{"workers":3,"request_timeout_seconds":6,"interval_seconds":.75,"max_total_samples":900}})
    for name in ["backend/app/agent/nodes.py", "backend/app/agent/prompts.py",
                 "backend/app/agent/state.py", "backend/app/agent/graph.py",
                 "backend/app/agent/evidence.py",
                 "backend/app/mcp_server/tools_logs.py", "backend/app/mcp_server/tools_metrics.py",
                 "infra/prometheus/prometheus.yml", "docker-compose.yml"]:
        destination = output / "source" / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, destination)
    traffic, commands, transitions, snapshots = [], [], [], []
    phase = "baseline"
    stopped = False
    stop = threading.Event()

    def mark(value):
        nonlocal phase
        phase = value
        transitions.append({"phase": value, "timestamp": time.time(), "iso": iso(time.time())})
        print(f"PHASE {value} {transitions[-1]['iso']}", flush=True)

    def command(action):
        if action not in {"stop", "start"}:
            raise ValueError("Only existing-container stop/start is permitted")
        argv = ["docker", "compose", "-p", PROJECT, action, "cart-svc"]
        record = {"argv": argv, "start": time.time()}
        commands.append(record)
        try:
            result = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, timeout=45)
            record.update(returncode=result.returncode, stdout=result.stdout, stderr=result.stderr)
            if result.returncode:
                raise RuntimeError(f"{action} failed: {result.stderr}")
        finally:
            record["end"] = time.time()

    def restore():
        command("start")
        deadline = time.monotonic() + 30
        while True:
            try:
                response = requests.get("http://localhost:5001/cart", timeout=1)
                response.raise_for_status()
                current = response.json()["items"]
                break
            except requests.RequestException:
                if time.monotonic() >= deadline:
                    raise RuntimeError("Cart failed to recover")
                time.sleep(.25)
        if current != cart_items:
            if current:
                raise RuntimeError("Cart changed externally; refusing to overwrite it")
            for item in cart_items:
                requests.post("http://localhost:5001/cart/add", json={"item": item}, timeout=3).raise_for_status()
        return requests.get("http://localhost:5001/cart", timeout=3).json()["items"]

    def snapshot(label):
        entry = {"phase": label, "timestamp": time.time(), "metrics": {}}
        for service, port in [("cart-svc",5001),("frontend-svc",5000),("checkout-svc",5003)]:
            try:
                response = requests.get(f"http://localhost:{port}/metrics", timeout=1)
                entry["metrics"][service] = {"status":response.status_code,"body":response.text}
            except requests.RequestException as exc:
                entry["metrics"][service] = {"error":str(exc)}
        response = requests.get("http://localhost:9090/api/v1/query", params={"query": "up"}, timeout=5)
        entry["prometheus_up"] = response.json()
        snapshots.append(entry)
        write_json(output / "metric_snapshots.json", snapshots)

    def sample(service, method, url):
        while not stop.is_set() and len(traffic) < 900:
            row = {"service":service,"method":method,"url":url,"phase":phase,
                   "start":time.time(),"status":None,"probe_id":uuid.uuid4().hex[:12]}
            try:
                response = requests.request(method,url,headers={"X-Trace-Id":row["probe_id"]},timeout=6)
                row.update(status=response.status_code,body=response.text)
            except requests.RequestException as exc:
                row["error"] = str(exc)
            row["end"] = time.time()
            traffic.append(row)
            stop.wait(.75)

    started = time.time()
    workers = [threading.Thread(target=sample,args=args,daemon=True) for args in [
        ("cart-svc","GET","http://localhost:5001/cart"),
        ("frontend-svc","GET","http://localhost:5000/"),
        ("checkout-svc","POST","http://localhost:5003/checkout")]]
    mark("baseline")
    for worker in workers:
        worker.start()
    try:
        snapshot("baseline")
        time.sleep(phase_seconds)
        mark("stopping")
        stopped = True
        command("stop")
        mark("outage")
        snapshot("outage")
        time.sleep(phase_seconds)
        mark("starting")
        restored_items = restore()
        stopped = False
        mark("recovery")
        snapshot("recovery")
        time.sleep(phase_seconds)
        snapshot("recovery_final")
    finally:
        try:
            if stopped:
                restored_items = restore()
        finally:
            stop.set()
            for worker in workers:
                worker.join(timeout=8)
            write_json(output / "capture_metadata.json", {"commands":commands,"transitions":transitions,
                       "traffic":traffic,"cart_before":cart_items})
    ended = time.time()
    after = inspect()
    assert [c["Id"] for c in before] == [c["Id"] for c in after], "Container IDs changed"
    assert all(c["State"]["Running"] for c in after), "Recovery service not running"
    write_json(output / "postflight.json", {"health":database_health(),"containers":after,
               "restored_cart_items":restored_items})
    state = {"incident_id":output.name,"trigger_reason":"Cart page failures and checkout errors reported",
             "affected_services":SERVICES,"start_time":iso(started),"end_time":iso(ended)}
    write_json(output / "incident_input.json", state)
    write_json(output / "ground_truth.json", {"cause":"Operator intentionally stopped existing cart-svc container using Docker Compose, then restarted it",
               "commands":commands,"transitions":transitions,"observed_outage":outage_bounds(traffic),
               "cart_preserved":cart_items==restored_items,
               "visibility_limit":"The operator action is not supplied to the agent. Dependency unavailability is inferable; why the process stopped is not."})
    supplemental = {}
    for service in SERVICES:
        response = requests.get("http://localhost:9090/api/v1/query_range", params={
            "query":f'up{{job="{service}"}}',"start":started,"end":ended,"step":"5s"},timeout=10)
        response.raise_for_status()
        supplemental[service] = response.json()
    write_json(output / "availability.json", supplemental)
    for service in SERVICES:
        result = subprocess.run(["docker","logs","--timestamps","--since",iso(started),
                                 "--until",iso(ended+1),f"{PROJECT}-{service}-1"],
                                capture_output=True,text=True,timeout=15,check=True)
        write_json(output / f"{service}-container-logs.json", {"stdout":result.stdout,"stderr":result.stderr})
    collector = asyncio.run(asyncio.wait_for(collect(state), timeout=150))
    write_json(output / "collector_raw.json", collector)
    write_json(output / "evidence.json", {"kind":"live","collector":collector,
               "model_visible_evidence":collector["collector_output"],"traffic":traffic,"supplemental":supplemental})
    print("CAPTURE COMPLETE", output, flush=True)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-service-restart", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--phase-seconds", type=int, default=30)
    args = parser.parse_args()
    if not args.allow_service_restart:
        parser.error("This explicitly authorized experiment stops/starts only the recovery cart container")
    run_capture(args.output,args.phase_seconds)


if __name__ == "__main__":
    main()
