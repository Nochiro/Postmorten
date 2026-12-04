"""Offline saved-postmortem verification. No MCP, model, HTTP, Docker or SQLite calls."""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path

from backend.app.agent.claim_verifier import verify_postmortem
from backend.app.agent.verification_context import read_implementation_context

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CAPTURE = ROOT / 'eval/captures/e2e-20261115T015424IST-b'


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n')


def evaluate_cases(state, profile, cases):
    """Curated regression labels are evaluation inputs, never verifier evidence."""
    results = []
    for case in cases:
        candidate = dict(state)
        candidate['draft'] = '## ' + case.get('section', 'Summary') + '\n' + case['text']
        report = verify_postmortem(candidate, profile, include_analysis=False)
        statuses = [claim['status'] for claim in report['claims']]
        passed = statuses == [case['expected_status']]
        results.append({**case, 'observed_statuses': statuses, 'passed': passed})
    # These labels are authored regressions, not an independent accuracy sample.
    false_positive = [r['id'] for r in results if r['expected_status'] == 'SUPPORTED' and r['observed_statuses'] != ['SUPPORTED']]
    false_negative = [r['id'] for r in results if r['expected_status'] in {'CONTRADICTED', 'INSUFFICIENT_EVIDENCE'} and r['observed_statuses'] == ['SUPPORTED']]
    return {'cases': results, 'passed': sum(r['passed'] for r in results), 'total': len(results),
            'false_positive_rejections': false_positive, 'false_negative_supports': false_negative,
            'limitation': 'Curated cases from one incident and controlled mutations, not an independent benchmark.'}


def run(capture, response, output, draft=None, cases=None):
    source = capture / response
    original = source.read_bytes()
    data = json.loads(original)
    state = data.get('result', data)
    if draft:
        state = {**state, 'draft': draft.read_text()}
    profile = read_implementation_context(capture / 'source')
    report = verify_postmortem(state, profile)
    output.mkdir(parents=True, exist_ok=False)
    write_json(output / 'verification.json', report)
    write_json(output / 'implementation-context.json', profile)
    write_json(output / 'review-result.json', {'review_status': 'blocked' if report['approval_blocked'] else 'needs_review',
                                              'claim_verification': report})
    (output / 'candidate.md').write_text(state.get('draft', ''))
    write_json(output / 'input-provenance.json', {'source_response': str(source.resolve()),
        'source_sha256': hashlib.sha256(original).hexdigest(),
        'draft_sha256': hashlib.sha256(state.get('draft', '').encode()).hexdigest(),
        'offline': True, 'model_calls': 0, 'live_experiments': 0,
        'source_evidence': 'Retrieved logs/metrics/runtime/catalog and implementation snapshot only; ground truth and human claim-audit labels are not used by the verifier.'})
    benchmark = None
    if cases:
        benchmark = evaluate_cases(state, profile, json.loads(cases.read_text()))
        write_json(output / 'regression-evaluation.json', benchmark)
    lines = ['# Offline claim consistency gate', '',
             f"Approval blocked: **{report['approval_blocked']}**. Human review is required; no model correction was attempted.", '',
             '| Classification | Claims |', '| --- | ---: |',
             *[f'| {key} | {value} |' for key, value in report['counts'].items()], '',
             f"Total: {report['total_claims']}. Critical blocking claims: {len(report['blocking_claim_numbers'])}.", '',
             '## Gate errors', '', *['- ' + value for value in report['gate_errors']], '',
             '## Claim results', '', '| # | Status | Type | Claim / explanation |', '| --- | --- | --- | --- |']
    for i, claim in enumerate(report['claims'], 1):
        explanation = '; '.join(c['explanation'] for c in claim['checks'])
        value = (claim['claim_text'] + ' — ' + explanation).replace('|', '\\|').replace('\n', ' ')
        lines.append(f"| {i} | {claim['status']} | {claim['claim_type']} | {value} |")
    lines += ['', '## Limits', '', *['- ' + value for value in report['limitations']], '',
              'Critical unverified prose fails closed. A matching identifier alone never constitutes semantic support.',
              'The classified claim count includes upstream findings and hypotheses and differs from the earlier assistant audit granularity.']
    if benchmark:
        lines += ['', '## Curated regression evaluation', '',
                  f"{benchmark['passed']}/{benchmark['total']} labels matched; false-positive rejections: {benchmark['false_positive_rejections']}; false-negative supports: {benchmark['false_negative_supports']}.",
                  benchmark['limitation']]
    (output / 'REPORT.md').write_text('\n'.join(lines) + '\n')
    if hashlib.sha256(source.read_bytes()).hexdigest() != hashlib.sha256(original).hexdigest():
        raise RuntimeError('Saved source changed during verification')
    manifest = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in output.iterdir() if p.is_file()}
    write_json(output / 'sha256-manifest.json', manifest)
    print(json.dumps({'output': str(output), 'total_claims': report['total_claims'], 'counts': report['counts'],
                      'approval_blocked': report['approval_blocked'], 'model_calls': 0, 'live_experiments': 0}))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--capture', type=Path, default=DEFAULT_CAPTURE)
    parser.add_argument('--response', default='api-budget-final/response.json')
    parser.add_argument('--draft', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--cases', type=Path)
    args = parser.parse_args()
    stamp = datetime.now(timezone(timedelta(hours=5, minutes=30))).strftime('%Y%m%dT%H%M%SIST')
    output = args.output or ROOT / 'eval/captures' / ('claim-gate-' + stamp)
    run(args.capture, args.response, output, args.draft, args.cases)


if __name__ == '__main__':
    main()
