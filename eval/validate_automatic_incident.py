"""Exactly one opt-in cart experiment; never submits a manual incident to the API.

Requires the separately approved monitoring activation. Reuses the capture harness
that restores the same cart container and its items in a finally block.
"""
import argparse
import threading
import time
from pathlib import Path

import requests
from eval.capture_recovery_incident import run_capture
from eval.evidence_capture import write_json


def run(output, token_file, api='http://localhost:8002', phase_seconds=30, timeout=600):
    output = Path(output)
    if output.exists():
        raise ValueError('Existing captures are never overwritten')
    if not 20 <= phase_seconds <= 60 or not 30 <= timeout <= 600:
        raise ValueError('Experiment bounds exceeded')
    token = Path(token_file).read_text().strip()
    headers = {'Authorization': 'Bearer ' + token}
    def get(path):
        r = requests.get(api + path, headers=headers, timeout=3)
        r.raise_for_status()
        return r.json()
    before = get('/alerts/incidents')
    if any(r['generation_status'] in {'pending', 'running'} for r in before):
        raise RuntimeError('An automatic investigation is already active')
    prior = {r['incident_id'] for r in before}
    r = requests.get('http://localhost:9090/api/v1/rules', timeout=3)
    r.raise_for_status()
    rules = r.json()
    configured = {rule['name'] for group in rules['data']['groups'] for rule in group['rules']}
    if not {'DemoServiceDown', 'DemoHigh5xx', 'DemoHighLatency'} <= configured:
        raise RuntimeError('Automatic alert rules are not loaded')
    if any(rule.get('alerts') for group in rules['data']['groups'] for rule in group['rules']):
        raise RuntimeError('Existing pending/firing alerts; refusing to mix experiments')
    requests.get('http://localhost:9093/-/ready', timeout=3).raise_for_status()
    observations, stop = [], threading.Event()
    def watch():
        while not stop.is_set() and len(observations) < 350:
            entry = {'timestamp': time.time()}
            for name, url in [('prometheus', 'http://localhost:9090/api/v1/alerts'),
                              ('alertmanager', 'http://localhost:9093/api/v2/alerts')]:
                try:
                    response = requests.get(url, timeout=2)
                    response.raise_for_status()
                    entry[name] = response.json()
                except (requests.RequestException, ValueError) as exc:
                    entry[name] = {'error': str(exc)}
            try:
                entry['incidents'] = get('/alerts/incidents')
            except requests.RequestException as exc:
                entry['intake_error'] = str(exc)
            observations.append(entry)
            stop.wait(2)
    worker = threading.Thread(target=watch, daemon=True)
    worker.start()
    try:
        # This is the only stop/start call. No retries of the experiment.
        run_capture(output, phase_seconds)
        write_json(output / 'automatic-rules-before.json', rules)
        deadline = time.monotonic() + timeout
        new = []
        while time.monotonic() < deadline:
            new = [r for r in get('/alerts/incidents') if r['incident_id'] not in prior]
            if new and all(r['generation_status'] in {'complete', 'failed'} for r in new):
                break
            time.sleep(2)
        records = [get('/alerts/incidents/' + r['incident_id']) for r in new]
        write_json(output / 'automatic-incidents.json', records)
        checks = {'exactly_one_automatic_incident': len(records) == 1,
                  'no_manual_incident_submission': True,
                  'all_episodes_resolved': bool(records) and all(r['lifecycle'] == 'resolved' for r in records),
                  'initial_and_recovery_evidence_saved': bool(records) and all(
                      r.get('initial_evidence') and r.get('recovery_evidence') for r in records),
                  'postmortem_and_gate_stored': bool(records) and all(
                      r['generation_status'] == 'complete' and r.get('result', {}).get('draft')
                      and r['result'].get('claim_verification') for r in records),
                  'no_automatic_approval': all(r.get('result', {}).get('review_status') != 'approved' for r in records)}
        checks = {key: bool(value) for key, value in checks.items()}
        write_json(output / 'automatic-e2e-checks.json', checks)
        if not all(checks.values()):
            raise RuntimeError('Automatic workflow incomplete; see saved checks. Do not repeat the outage without approval.')
        return records
    finally:
        stop.set()
        worker.join(timeout=10)
        if output.exists():
            write_json(output / 'automatic-observations.json', observations)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--allow-service-restart', action='store_true')
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--token-file', default='backend/data/webhook-token', type=Path)
    args = parser.parse_args()
    if not args.allow_service_restart:
        parser.error('Explicit --allow-service-restart required; performs one recovery-cart outage')
    run(args.output, args.token_file)


if __name__ == '__main__':
    main()
