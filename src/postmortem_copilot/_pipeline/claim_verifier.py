"""Offline, conservative consistency checks. No model, HTTP, Docker or DB access.

SUPPORTED means a recognized proposition matches the cited source, not that an
arbitrary sentence was proved by an existing identifier. Unrecognized prose is
NOT_CHECKABLE. Observational absence never proves a universal negative.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
import re
import unicodedata

from .evidence import catalog, counter_summary, evidence_id

SUPPORTED = 'SUPPORTED'
CONTRADICTED = 'CONTRADICTED'
INSUFFICIENT = 'INSUFFICIENT_EVIDENCE'
NOT_CHECKABLE = 'NOT_CHECKABLE'
STATUSES = (SUPPORTED, CONTRADICTED, INSUFFICIENT, NOT_CHECKABLE)
IDS = re.compile(r'\b[EF][0-9a-fA-F]{12}\b')
SERVICES = re.compile(r'\b[a-z][a-z0-9]*(?:-[a-z0-9]+)*-svc\b')
CLOCK = re.compile(r'(?:(\d{4}-\d{2}-\d{2})[T ])?(\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?(Z|[+-]\d{2}:\d{2})?')
NUMBER = r'(-?\d+(?:\.\d+)?)'
PRIORITY = {SUPPORTED: 0, NOT_CHECKABLE: 1, INSUFFICIENT: 2, CONTRADICTED: 3}
CRITICAL = {'timeline', 'availability', 'metrics', 'lifecycle', 'root_cause', 'provider', 'coverage', 'other'}


def normalize(text):
    text = unicodedata.normalize('NFKC', text)
    for char in '\u2010\u2011\u2012\u2013\u2014\u2212':
        text = text.replace(char, '-')
    return re.sub(r'[*`]', '', text).replace('\u2192', ' -> ')


def timestamp(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp()


@dataclass
class Claim:
    text: str
    section: str
    origin: str
    line: int
    referenced_ids: list
    claim_type: str
    context: str = ''


def claim_type(text, section):
    value = normalize(text).lower()
    section = section.lower()
    if 'remediation' in section or 'recommendation' in section or 'additional evidence' in section:
        return 'recommendation'
    if 'root cause' in section or section == 'hypotheses':
        return 'root_cause'
    if re.search(r'coverage|stderr|queue.loss|300.lines|retention', value):
        return 'coverage'
    if re.search(r'counter|reset|latency|rate|per.second|requests_total|histogram|scrape interval', value):
        return 'metrics'
    if CLOCK.search(value) or re.search(r'duration|lasted|downtime|outage.*seconds|window.*seconds', value):
        return 'timeline'
    if re.search(r'container|sigterm|sigkill|exit.?code|exit\s*137|kill.signal', value):
        return 'lifecycle'
    if re.search(r'healthy|unavailable|reachable|502|up\s*[= ]\s*[01]|served|recovered', value):
        return 'availability'
    if re.search(r'cause|trigger|initiator|because|due to', value):
        return 'root_cause'
    return 'other'


def extract_claims(state, include_analysis=True, limit=256):
    """Preserve original text/source lines; citations have paragraph or row scope."""
    claims = []
    section = 'Preamble'
    paragraph, start_line = [], 1

    def add(text, sec, origin, line, inherited=(), context=''):
        text = text.strip()
        if text:
            refs = list(dict.fromkeys(IDS.findall(text) or inherited))
            claims.append(Claim(text, sec, origin, line, refs, claim_type(text, sec), context))

    def sentences(body, sec, origin, line, inherited=()):
        refs = IDS.findall(body) or inherited
        for sentence in re.split(r'(?<=[.!?])\s+(?=[A-Z*`])|;\s+(?=[A-Za-z*`])|\s+but\s+|\s+whereas\s+|\s+and\s+(?=(?:the\s+)?[a-zA-Z-]+(?:\s+[a-zA-Z-]+){0,2}\s+(?:caused|triggered)\b)', body):
            add(sentence, sec, origin, line, refs, body)

    def flush():
        if not paragraph:
            return
        body = ' '.join(paragraph)
        # Do not split decimal timestamps, abbreviations or bracketed citations.
        sentences(body, section, 'draft', start_line)
        paragraph.clear()

    for line_number, line in enumerate(state.get('draft', '').splitlines(), 1):
        heading = re.match(r'^#{1,6}\s+(.+)$', line)
        if heading:
            flush()
            section = heading.group(1).strip()
            continue
        if not line.strip():
            flush()
            continue
        if line.lstrip().startswith('|'):
            flush()
            cells = [cell.strip() for cell in line.strip().strip('|').split('|')]
            if all(re.fullmatch(r'[:\- ]*', cell) for cell in cells) or cells[0].lower() in {'event', 'observation', 'factor'}:
                continue
            add(' | '.join(cells), section, 'draft', line_number)
        elif re.match(r'^\s*(?:[-*]|\d+\.)\s+', line):
            flush()
            start_line = line_number
            paragraph.append(re.sub(r'^\s*(?:[-*]|\d+\.)\s+', '', line))
        else:
            if not paragraph:
                start_line = line_number
            paragraph.append(line.strip())
    flush()
    if include_analysis:
        for i, finding in enumerate(state.get('correlated_findings', [])):
            if isinstance(finding, dict) and finding.get('description'):
                sentences(finding['description'], 'Correlated Findings', f'correlated_findings[{i}]', 0, finding.get('evidence_ids', []))
        for i, hypothesis in enumerate(state.get('hypotheses', [])):
            if isinstance(hypothesis, dict) and hypothesis.get('root_cause'):
                sentences(hypothesis['root_cause'], 'Hypotheses', f'hypotheses[{i}]', 0, hypothesis.get('evidence_ids', []))
    return claims[:limit], len(claims) > limit


class EvidenceIndex:
    def __init__(self, state):
        self.state = state
        provided = state.get('evidence_catalog')
        # Never manufacture a measured configuration from catalog({}) defaults.
        self.items = dict(provided) if provided else {
            k: v for k, v in catalog(state).items()
            if v['kind'] not in {'metric_collection', 'request_routes'}
        }
        self.integrity_errors = [key for key, value in self.items.items() if evidence_id(value) != key]
        self.items = {k: v for k, v in self.items.items() if k not in self.integrity_errors}
        self.findings = {f.get('finding_id'): f for f in state.get('correlated_findings', []) if isinstance(f, dict)}
        # Counterexamples/recovery checks use all retrieved rows, not just prompt selection.
        for service, payload in state.get('logs', {}).items():
            for row in payload.get('logs', []) if isinstance(payload, dict) else []:
                entry = dict(row)
                if isinstance(entry.get('timestamp'), (int, float)):
                    entry['timestamp_utc'] = datetime.fromtimestamp(entry['timestamp'], timezone.utc).isoformat()
                item = {'kind': 'log', 'service': service, 'entry': entry}
                self.items.setdefault(evidence_id(item), item)

    def of(self, kind, services=()):
        return [(key, item) for key, item in self.items.items()
                if item.get('kind') == kind and (not services or item.get('service') in services)]

    def refs(self, claim):
        ids, unknown = [], []
        for key in claim.referenced_ids:
            if key.startswith('F'):
                finding = self.findings.get(key)
                if not finding:
                    unknown.append(key)
                    continue
                ids.extend(finding.get('evidence_ids', []))
            else:
                ids.append(key)
        unknown.extend(key for key in ids if key not in self.items)
        return list(dict.fromkeys(key for key in ids if key in self.items)), sorted(set(unknown))

    def services(self, text, refs=()):
        normalized = normalize(text).lower()
        registered = self.state.get('affected_services', [])
        found = list(dict.fromkeys(SERVICES.findall(normalized) + [name for name in registered if re.search(r'(?<![a-z0-9_.-])' + re.escape(name.lower()) + r'(?![a-z0-9_.-])', normalized)]))
        return found or list(dict.fromkeys(self.items[key]['service'] for key in refs if self.items[key].get('service')))

    def metrics(self, services=(), name=None, status=None):
        return [(key, item) for key, item in self.of('metric', services)
                if (name is None or item.get('metric') == name)
                and (status is None or item.get('labels', {}).get('http_status') == status)]

    def events(self, services=(), action=None):
        return [(key, item) for key, item in self.of('container_event', services)
                if action is None or item['entry'].get('action') == action]


def result(rule, status, explanation, ids=(), **details):
    return {'rule': rule, 'fact_status': status, 'status': status, 'explanation': explanation,
            'evidence_ids': list(dict.fromkeys(ids)), **details}


class Verifier:
    def __init__(self, state, implementation=None):
        self.state = state
        self.index = EvidenceIndex(state)
        self.implementation = implementation or {}

    def verify_claim(self, claim):
        refs, unknown = self.index.refs(claim)
        text = normalize(claim.text).lower()
        services = self.index.services(claim.text, refs)
        checks = []
        if unknown:
            checks.append(result('citation.unknown', INSUFFICIENT, 'Referenced identifiers do not exist in retrieved evidence.', unknown_ids=unknown))
        for checker in (self.timeline, self.metrics, self.availability, self.lifecycle, self.cause, self.coverage, self.recommendations):
            try:
                checks.extend(checker(claim, text, services, refs))
            except (KeyError, TypeError, ValueError, OverflowError) as exc:
                checks.append(result('source.malformed', INSUFFICIENT,
                                     'The referenced evidence cannot be interpreted by this rule: ' + type(exc).__name__))
        if not checks:
            checks.append(result('grammar.unrecognized', NOT_CHECKABLE,
                                 'No deterministic rule verifies this proposition. Existing citation IDs are not proof.'))
        for check in checks:
            ids = check['evidence_ids']
            check['evidence'] = [{'evidence_id': key, 'source_record': self.index.items[key]} for key in ids[:8] if key in self.index.items]
            check['evidence_record_count'] = len(ids)
            check['evidence_records_truncated'] = len(ids) > 8
            check['matched_referenced_ids'] = sorted(set(refs) & set(ids))
            if check['fact_status'] == SUPPORTED and ids and check.get('require_citation', True):
                groups = check.get('required_evidence_groups') or [ids]
                if any(not (set(refs) & set(group)) for group in groups):
                    check['status'] = INSUFFICIENT
                    check['citation_support'] = 'MISSING' if not refs else 'DOES_NOT_SUPPORT_CLAIM'
                    check['explanation'] += ' The fact matches retrieved data, but the local citation does not support it.'
                else:
                    check['citation_support'] = 'SUPPORTED_FOR_THIS_RULE'
                    if check['rule'].startswith(('timeline.', 'metrics.counter', 'metrics.sampled_rate', 'metrics.latency', 'lifecycle.')):
                        check['confidence'] = {'level': 'high', 'scope': 'This explicit value/source comparison only; not calibrated diagnostic confidence.'}
            elif check['fact_status'] == CONTRADICTED:
                check['citation_support'] = 'COUNTEREVIDENCE_FOUND'
        status = max((check['status'] for check in checks), key=PRIORITY.get)
        critical = claim.claim_type in CRITICAL
        blocking = bool(unknown) or status == CONTRADICTED or (critical and status != SUPPORTED)
        return {'claim_text': claim.text, 'claim_type': claim.claim_type, 'section': claim.section,
                'origin': claim.origin, 'line': claim.line, 'referenced_evidence_ids': claim.referenced_ids,
                'valid_resolved_ids': refs, 'unknown_ids': unknown, 'critical': critical,
                'status': status, 'blocks_approval': blocking, 'checks': checks}

    def timeline(self, claim, text, services, refs):
        checks = []
        dates = []
        for match in CLOCK.finditer(normalize(claim.text)):
            date, clock, fraction, zone = match.groups()
            if not date:
                start = self.state.get('start_time', '')
                if not start:
                    continue
                date = start[:10]
            try:
                value = timestamp(date + 'T' + clock + ('.' + fraction if fraction else '') + (zone or '+00:00'))
                dates.append((value, 10 ** -len(fraction) if fraction else 1.0, match.group(0)))
            except (ValueError, OverflowError):
                continue
        source = []
        if 'observation window' in text or 'investigation window' in text:
            for key, item in self.index.of('investigation_window'):
                for field in ['start_time', 'end_time']:
                    if item.get(field):
                        source.append((key, timestamp(item[field]), field))
        elif re.search(r'up\b|scrape|metric.*[01]', text) and dates:
            for key, item in self.index.metrics(services, 'up'):
                source.extend((key, float(t), f'up={v}') for t, v in item.get('datapoints', []))
        else:
            action = ('kill' if re.search(r'kill|sigterm|sigkill', text) else
                      'die' if re.search(r'\bdie\b|exit', text) else 'stop' if 'stop event' in text else
                      'start' if 'start event' in text or 'container start' in text else None)
            if action:
                events = self.index.events(services, action)
                signal = '15' if 'sigterm' in text and 'sigkill' not in text else '9' if 'sigkill' in text and 'sigterm' not in text else None
                for key, item in events:
                    if signal is None or str(item['entry'].get('signal')) == signal:
                        source.append((key, item['entry']['timestamp'], action))
            else:
                for key, item in self.index.of('log', services):
                    row = item['entry']
                    if re.search(r'error|failure|dns', text) and row.get('level') != 'ERROR':
                        continue
                    if re.search(r'success|recover|normal|homepage|order placed', text) and row.get('level') == 'ERROR':
                        continue
                    source.append((key, row.get('timestamp', 0), row.get('message', '')))
        if dates and re.search(r'counter|requests_total', text):
            source = [(key, float(t), 'counter sample') for key, item in self.index.metrics(services, 'requests_total')
                      for t, _ in item.get('datapoints', [])]
        if claim.claim_type == 'recommendation':
            return []  # Desired future investigation times are not observed facts.
        for value, precision, literal in dates:
            candidates = source
            # Match each timestamp to its nearest stated lifecycle predicate.
            prefix = normalize(claim.text).split(literal, 1)[0].lower()
            predicates = list(re.finditer(r'\bsigterm\b|\bsigkill\b|\bstop\b|\bdie\b|\bstarted again\b|\bstart event\b', prefix))
            if predicates and not re.search(r'up\b|counter|requests_total', text):
                predicate = predicates[-1].group(0)
                action = {'sigterm': 'kill', 'sigkill': 'kill', 'stop': 'stop', 'die': 'die',
                          'started again': 'start', 'start event': 'start'}[predicate]
                signal = {'sigterm': '15', 'sigkill': '9'}.get(predicate)
                candidates = [(key, item['entry']['timestamp'], action) for key, item in self.index.events(services, action)
                              if signal is None or str(item['entry'].get('signal')) == signal]
            matching = [(key, observed, label) for key, observed, label in candidates
                        if value - precision / 2 - 1e-6 <= observed < value + precision + 1e-6]
            if matching:
                checks.append(result('timeline.timestamp', SUPPORTED, 'Timestamp matches the stated kind of observation at its written precision.',
                                     [m[0] for m in matching], claimed=literal, observed=[m[1] for m in matching], precision_seconds=precision))
            elif candidates:
                # A timestamp unsupported by this source is not automatically false.
                conflict = any(key in refs for key, _, _ in candidates)
                checks.append(result('timeline.timestamp', CONTRADICTED if conflict else INSUFFICIENT, 'No cited observation of the stated kind matches this timestamp.',
                                     [m[0] for m in candidates[:4]], claimed=literal))
            else:
                checks.append(result('timeline.source_missing', INSUFFICIENT, 'No appropriate timestamp-bearing source is available.', claimed=literal))
        if dates and re.search(r'first\b.*(?:success|recover)|logs? resumed|recover.*first logged', text):
            for service in services:
                starts = self.index.events([service], 'start')
                if not starts:
                    checks.append(result('timeline.recovery_missing', INSUFFICIENT, 'Earliest post-restart recovery needs a retrieved start boundary.'))
                    continue
                boundary = min(item['entry']['timestamp'] for _, item in starts)
                healthy = [(key, row['entry']['timestamp']) for key, row in self.index.of('log', [service])
                           if row['entry'].get('level') != 'ERROR' and row['entry'].get('timestamp', 0) >= boundary]
                if not healthy:
                    checks.append(result('timeline.recovery_missing', INSUFFICIENT, 'No successful response after the start event was retrieved.', [k for k, _ in starts]))
                    continue
                first = min(healthy, key=lambda row: row[1])
                matches = any(v - q / 2 - 1e-6 <= first[1] < v + q + 1e-6 for v, q, _ in dates)
                checks.append(result('timeline.first_recovery', SUPPORTED if matches else CONTRADICTED,
                                     'Compare the claimed first success with the earliest retrieved healthy response after restart.',
                                     [first[0]], earliest_recovery=first[1]))
        if dates and re.search(r'(?:observation|investigation) window.*(?:first|last) logs', text):
            logs = self.index.of('log')
            if logs:
                first = 'first' in text
                key, item = (min if first else max)(logs, key=lambda pair: pair[1]['entry'].get('timestamp', 0))
                actual = item['entry']['timestamp']
                matches = any(v - q / 2 - 1e-6 <= actual < v + q + 1e-6 for v, q, _ in dates)
                checks.append(result('timeline.window_is_not_log_boundary', SUPPORTED if matches else CONTRADICTED,
                                     'An investigation boundary is not the timestamp of the first/last log.', [key], actual_log_boundary=actual))
        if len(dates) >= 2 and re.search(r'recovery is bounded|recovery (?:was|is) between', text) and 'scrape recovery' not in text:
            lower = min(v for v, _, _ in dates)
            starts = self.index.events(services, 'start')
            for start_key, item in starts:
                service = item['service']
                healthy = [(key, row['entry']['timestamp']) for key, row in self.index.of('log', [service])
                           if row['entry'].get('level') != 'ERROR' and row['entry'].get('timestamp', 0) >= item['entry']['timestamp']]
                if healthy:
                    first = min(healthy, key=lambda row: row[1])
                    if first[1] < lower - 1e-3:
                        checks.append(result('timeline.recovery_bound_excludes_success', CONTRADICTED,
                                             'A retrieved successful response precedes this claimed recovery lower bound. Scrape transitions do not bound physical business recovery.',
                                             [first[0], start_key], earlier_success=first[1], claimed_lower_bound=lower))
        duration = re.search(r'(?:lasted|duration (?:was|of|is)|down for|unavailable for|downtime (?:was|of|is))\s*(?:exactly |approximately |about |~)?' + NUMBER + r'\s*(seconds?|s\b|minutes?)', text)
        if duration:
            claimed = float(duration[1]) * (60 if duration[2].startswith('minute') else 1)
            windows = self.index.of('investigation_window')
            investigation_only = bool(re.search(r'(?:investigation|observation) window', text)) and not re.search(r'outage|downtime|unavailable', text)
            for key, window in windows:
                if window.get('start_time') and window.get('end_time'):
                    span = timestamp(window['end_time']) - timestamp(window['start_time'])
                    if investigation_only:
                        checks.append(result('timeline.investigation_duration', SUPPORTED if abs(span-claimed) <= 1 else CONTRADICTED,
                                             'Compare the explicitly stated investigation duration with its own bounds.', [key], observed_seconds=span))
                    if abs(span - claimed) <= 1 and 'investigation' not in text and 'observation' not in text:
                        checks.append(result('timeline.window_is_not_outage', CONTRADICTED,
                                             'The asserted outage duration is the investigation span, which includes healthy traffic.', [key], investigation_seconds=span))
            stops, starts = self.index.events(services, 'stop'), self.index.events(services, 'start')
            spans = [(a, b, y['entry']['timestamp'] - x['entry']['timestamp']) for a, x in stops for b, y in starts
                     if x.get('service') == y.get('service') and y['entry']['timestamp'] > x['entry']['timestamp']]
            if spans and not investigation_only:
                a, b, observed = min(spans, key=lambda row: abs(row[2] - claimed))
                checks.append(result('timeline.duration', INSUFFICIENT if re.search(r'\bexact(?:ly)?\b', text) else
                                     SUPPORTED if abs(observed - claimed) <= 1 else CONTRADICTED,
                                     'Stop/start elapsed time is observed; it does not establish an exact physical or user-impact duration.', [a, b],
                                     claimed_seconds=claimed, observed_stop_start_seconds=observed, required_evidence_groups=[[a], [b]]))
            elif not checks:
                checks.append(result('timeline.duration_missing', INSUFFICIENT, 'No retrieved boundaries justify this numerical duration.'))
        return checks

    def metrics(self, claim, text, services, refs):
        checks = []
        if 'scrape interval' in text or 'samples every' in text or 'scrape frequency' in text:
            match = re.search(r'(?:interval[^.;\n]{0,45}?|samples every\s*)' + NUMBER + r'\s*(?:seconds?|s\b)', text)
            if match and claim.claim_type != 'recommendation':
                sources = self.index.of('metric_collection')
                if sources:
                    for key, source in sources:
                        expected = source['scrape_interval_seconds']
                        checks.append(result('metrics.scrape_interval', SUPPORTED if float(match[1]) == expected else CONTRADICTED,
                                             'Compare to the recorded collection configuration.', [key], claimed=float(match[1]), observed=expected))
                else:
                    checks.append(result('metrics.scrape_interval', INSUFFICIENT, 'No recorded scrape configuration.'))
        metric_claim = bool(re.search(r'counter|requests_total|sampled increase|\breset\b', text))
        if metric_claim and re.search(r'in.flight requests?|requests? in.flight', text) and re.search(r'loss|lost|drop|abort|discard', text):
            negated = bool(re.search(r'(?:does |do )?not (?:prove|confirm|establish)|not (?:proof|evidence)', text))
            checks.append(result('metrics.reset_not_inflight_loss', SUPPORTED if negated else INSUFFICIENT,
                                 'A process counter reset does not measure lost in-flight requests; request-lifecycle evidence is required.',
                                 [key for key, _ in self.index.metrics(services, 'requests_total')], require_citation=not negated))
        if metric_claim:
            code = re.search(r'\b(200|400|500|502|503)\b', text)
            metrics = self.index.metrics(services, 'requests_total', code[1] if code else None)
            # A local metric citation is more specific than an ambiguous service mention.
            cited = [(key, value) for key, value in metrics if key in refs]
            if cited:
                metrics = cited
            changed = re.search(r'(?:from\s*)' + NUMBER + r'\s*(?:->|to)\s*' + NUMBER, text)
            increase = re.search(r'(?:increase(?:d|s)?(?: by| of)?|rose by|growth of)\s*' + NUMBER, text)
            for key, item in metrics:
                points = item.get('datapoints', [])
                if not points:
                    continue
                summary = counter_summary(points)
                if changed:
                    actual = [summary['first_sample'][1], summary['last_sample'][1]]
                    expected = [float(changed[1]), float(changed[2])]
                    checks.append(result('metrics.counter_values', SUPPORTED if actual == expected else CONTRADICTED,
                                         'Counter endpoints, not the delta, determine a from/to claim.', [key], claimed=expected, observed=actual))
                if increase:
                    observed = summary['observed_reset_aware_increase']
                    amount = float(increase[1])
                    checks.append(result('metrics.counter_increase', SUPPORTED if math.isclose(observed, amount, rel_tol=1e-3, abs_tol=1e-6) else CONTRADICTED,
                                         'Recompute the reset-aware increase from saved samples; it is not an exact incident count.', [key], claimed=amount, observed=observed))
                if re.search(r'reset', text) and re.search(r'traffic (?:burst|growth|spike)|(?:increase|growth).*artifact|artifact.*(?:increase|growth)', text):
                    if summary['observed_resets']:
                        negated = bool(re.search(r'not (?:proof|evidence) of (?:a )?traffic|not (?:a )?traffic|not (?:a |an )?(?:fictitious |reset )?artifact|not (?:prove|indicate|mean|reflect|cause).{0,25}(?:traffic|growth)', text))
                        checks.append(result('metrics.reset_interpretation', SUPPORTED if negated else CONTRADICTED,
                                             'A reset is not traffic growth. A correctly reset-aware increase is observed activity, not a fictitious reset artifact.',
                                             [key], observed_resets=summary['observed_resets'], observed_increase=summary['observed_reset_aware_increase']))
            if (changed or increase) and not metrics:
                checks.append(result('metrics.counter_missing', INSUFFICIENT, 'No matching request-counter samples support this number.'))
        rate = re.search(NUMBER + r'\s*(?:requests? per second|requests?/s|rps\b)', text)
        if rate:
            metrics = self.index.metrics(services, 'requests_total')
            cited = [(key, value) for key, value in metrics if key in refs]
            if len(cited) == 1:
                key, item = cited[0]
                summary = counter_summary(item['datapoints'])
                seconds = summary['last_sample'][0] - summary['first_sample'][0]
                observed = summary['observed_reset_aware_increase'] / seconds if seconds > 0 else None
                if not re.search(r'sampl|observed|between.*samples', text):
                    checks.append(result('metrics.rate_scope', INSUFFICIENT, 'Only a sampled-window mean rate can be computed, not an exact incident or instantaneous rate.', [key]))
                else:
                    checks.append(result('metrics.sampled_rate', SUPPORTED if observed is not None and math.isclose(float(rate[1]), observed, rel_tol=.01, abs_tol=.001) else CONTRADICTED,
                                         'Compute reset-aware delta / elapsed sampled seconds.', [key], observed_rate=observed, claimed_rate=float(rate[1])))
            else:
                checks.append(result('metrics.rate_missing', INSUFFICIENT, 'A numerical rate requires a specific counter and sampled interval.'))
        if 'latency' in text or 'duration_seconds_sum' in text:
            if re.search(r'(?:raw|cumulative|_sum).*?(?:proves?|indicat|shows?).*?(?:spike|mean|average|latency)', text):
                negated = bool(re.search(r'(?:does |do )?not (?:prove|indicate|show)|not (?:proof|evidence)', text))
                checks.append(result('metrics.raw_histogram', SUPPORTED if negated else CONTRADICTED, 'A cumulative sum alone does not establish interval latency.',
                                     [key for key, _ in self.index.metrics(services) if 'duration_seconds_sum' in self.index.items[key].get('metric', '')]))
            latency = re.search(r'(?:mean|average|maximum interval mean|latency (?:was|of|is))[^.;]{0,20}?' + NUMBER + r'\s*(ms|milliseconds?|seconds?|s\b)', text)
            if latency:
                observed_sources = self.index.of('sampled_latency', services)
                values = [(key, item['maximum_interval_mean'][2] if 'maximum' in text else item['covered_mean_seconds']) for key, item in observed_sources]
                amount = float(latency[1]) / (1000 if latency[2].startswith('m') else 1)
                matching = [(key, value) for key, value in values if math.isclose(value, amount, rel_tol=.02, abs_tol=1e-4)]
                if re.search(r'incident mean|incident average|outage mean|outage average', text):
                    checks.append(result('metrics.latency_scope', INSUFFICIENT, 'The saved deltas cover sampled investigation intervals, not a separately measured incident mean.', [key for key, _ in values]))
                else:
                    checks.append(result('metrics.latency', SUPPORTED if matching else CONTRADICTED if values else INSUFFICIENT,
                                         'Compare against matched histogram-component deltas, preserving their sampled scope.', [key for key, _ in matching or values], claimed_seconds=amount,
                                         observed_seconds=[value for _, value in values]))
        if re.search(r'no (?:missing samples|scrape gaps)|continuous samples|complete (?:metric|scrape)', text):
            checks.append(result('metrics.sample_completeness', INSUFFICIENT, 'Range-query steps/lookback do not prove that every underlying scrape succeeded.'))
        if 'returned samples' in text and re.search(r'no gaps|gap of', text):
            configs = self.index.of('metric_collection')
            step = configs[0][1].get('availability_query_step_seconds') if configs else None
            for key, item in self.index.metrics(services, 'up'):
                times = sorted(float(t) for t, _ in item.get('datapoints', []))
                gaps = [b-a for a, b in zip(times, times[1:]) if step and b-a > step+1e-3]
                if step:
                    checks.append(result('metrics.returned_sample_gaps', CONTRADICTED if gaps and 'no gaps' in text else
                                         SUPPORTED if not gaps and 'no gaps' in text else INSUFFICIENT,
                                         'Returned range-query coverage is distinct from underlying scrape completeness.', [key], query_step=step, returned_gaps=gaps))
        return checks

    def availability(self, claim, text, services, refs):
        checks = []
        if claim.claim_type == 'recommendation':
            return checks
        up_literal = re.search(r'\bup(?: metric)?\s*(?:=|(?:remained|was|is|stayed|showed|observed as)\s*)\s*([01])\b', text)
        continuous = bool(re.search(r'throughout|entire (?:incident|outage|window)|continu(?:ed|ously)|all requests|always healthy|never failed', text))
        business = bool(re.search(r'healthy|business|success|home|checkout|requests', text))
        cited_up_services = {item['service'] for key, item in self.index.metrics(services, 'up') if key in refs}
        for service in services:
            ups = self.index.metrics([service], 'up')
            errors = []
            for key, item in self.index.metrics([service], 'requests_total'):
                status = item.get('labels', {}).get('http_status', '')
                if status.startswith('5') and item.get('datapoints') and counter_summary(item['datapoints'])['observed_reset_aware_increase'] > 0:
                    errors.append(key)
            zero = [key for key, item in ups if any(float(v) == 0 for _, v in item.get('datapoints', []))]
            if continuous and re.search(r'healthy|success|no failures|never failed', text):
                contradictions = errors or zero
                checks.append(result('availability.continuous_health', CONTRADICTED if contradictions else INSUFFICIENT,
                                     'A failed scrape or observed business-error increase contradicts continuous health; absence of failures does not prove it.', contradictions))
            if up_literal and (not cited_up_services or service in cited_up_services):
                requested = up_literal[1]
                values = [(key, [float(v) for _, v in item.get('datapoints', [])]) for key, item in ups]
                matching = [key for key, samples in values if samples and (all(v == float(requested) for v in samples) if continuous else float(requested) in samples)]
                if not business or not re.search(r'(?:proves?|means?|therefore|showing).*?(?:healthy|success|business)', text):
                    checks.append(result('availability.scrape_observation', SUPPORTED if matching else CONTRADICTED if values else INSUFFICIENT,
                                         'up describes observed scrape reachability only, not business availability.', matching or [key for key, _ in values]))
            if business and re.search(r'up\s*=\s*1.*(?:proves?|means?|therefore).*?(?:healthy|success)|healthy.*because.*up', text):
                negated = bool(re.search(r'(?:does |do )?not (?:prove|mean)|not (?:proof|evidence)', text))
                checks.append(result('availability.up_is_not_business_success', SUPPORTED if negated else CONTRADICTED, 'Scrape reachability cannot establish successful business routes.', errors + [key for key, _ in ups]))
            if re.search(r'\b(?:unavailable|unreachable|was down)\b', text) and not re.search(r'throughout|entire|because|due to', text):
                stops = self.index.events([service], 'stop') + self.index.events([service], 'die')
                if stops and zero:
                    checks.append(result('availability.observed_unavailability', SUPPORTED,
                                         'Retained termination events and failed scrape observations corroborate unavailability within the window, not an exact continuous duration.',
                                         [key for key, _ in stops] + zero))
        failures = re.search(r'(?:returned|observed|served)\s*(?:http\s*)?502\s*(?:for\s*)?' + NUMBER + r'\s*requests', text)
        if failures:
            for key, item in self.index.metrics(services, 'requests_total', '502'):
                summary = counter_summary(item['datapoints'])
                checks.append(result('availability.observed_errors', INSUFFICIENT if not re.search(r'sampl|counter|observed', text) else
                                     SUPPORTED if float(failures[1]) == summary['observed_reset_aware_increase'] else CONTRADICTED,
                                     'Counter deltas support sampled errors; HTTP client outcomes require separate client/probe evidence.', [key], observed=summary['observed_reset_aware_increase']))
        if re.search(r'client.visible.*(?:nameresolutionerror|dns exception)|clients?.*(?:received|saw).*nameresolutionerror', text):
            checks.append(result('availability.error_body', CONTRADICTED, 'Verified caller routes return generic JSON, not the server-side DNS exception.', [key for key, _ in self.index.of('request_routes')]))
        if re.search(r'no other services|no users were affected|no outside impact', text):
            checks.append(result('availability.unobserved_scope', INSUFFICIENT, 'The retrieved service set cannot prove absence of effects in unobserved services/users.'))
        for phrase in ['nameresolutionerror', 'connection refused', 'empty cart']:
            if phrase in text and not re.search(r'no |not |without ', text):
                candidates = [(key, item) for key, item in self.index.of('log', services) + self.index.of('stderr_log', services)
                              if phrase in item['entry'].get('message', '').lower()]
                checks.append(result('availability.actual_error_message', SUPPORTED if candidates else INSUFFICIENT,
                                     'Match the quoted exception/error wording in actual retrieved records.', [key for key, _ in candidates]))
        if re.search(r'up(?: metric)?.*showed 0 for a ', text):
            span = re.search(NUMBER + r'[ -]second (?:window|span)', text)
            for key, item in self.index.metrics(services, 'up'):
                zeros = [float(t) for t, value in item.get('datapoints', []) if float(value) == 0]
                if span and zeros:
                    measured = max(zeros)-min(zeros)
                    checks.append(result('availability.zero_sample_span', SUPPORTED if abs(measured-float(span[1])) < 1e-3 else CONTRADICTED,
                                         'This measures the zero-sample span, not exact physical downtime.', [key], observed_seconds=measured))
        return checks

    def lifecycle(self, claim, text, services, refs):
        checks = []
        if claim.claim_type == 'recommendation':
            return checks
        no_restart = bool(re.search(r'(?:without|no|never) (?:a |was )?(?:visible )?(?:service |container )?restart', text))
        no_stop = bool(re.search(r'(?:not|never) (?:been )?(?:stopped|terminated)', text))
        assertions = []
        if re.search(r'\bsigterm\b|signal\s*15\b', text):
            assertions.append(('kill', 'signal', '15'))
        if re.search(r'\bsigkill\b|signal\s*9\b', text):
            assertions.append(('kill', 'signal', '9'))
        exit_code = re.search(r'exit(?:ed)?(?: with)?(?: code)?\s*' + NUMBER, text)
        if exit_code:
            assertions.append(('die', 'exit_code', str(int(float(exit_code[1])))))
        if not no_stop and re.search(r'(?:container|\b[a-z-]+-svc).*?(?:terminated|stopped)|container stop event|container stop sequence', text):
            assertions.append(('stop', None, None))
        if not no_restart and re.search(r'(?:container|cart.svc).*(?:restarted|started again)|container start event|followed by (?:a )?restart', text):
            assertions.append(('start', None, None))
        for action, field, expected in assertions:
            candidates = self.index.events(services, action)
            if action == 'stop' and 'stop event' not in text:
                # Death is direct proof of a terminated process, but not of the
                # distinct Docker 'stop' operation or its initiator.
                candidates += self.index.events(services, 'die')
            matched = [key for key, item in candidates if field is None or str(item['entry'].get(field)) == expected]
            status = SUPPORTED if matched else CONTRADICTED if candidates and field else INSUFFICIENT
            checks.append(result('lifecycle.' + action + ('.' + field if field else ''), status,
                                 'Compare the specific lifecycle action/value against retained events; another event type is not proof.',
                                 matched or [key for key, _ in candidates], expected=expected))
        if no_restart:
            starts = self.index.events(services, 'start')
            checks.append(result('lifecycle.no_restart', CONTRADICTED if starts else INSUFFICIENT,
                                 'Absence of a startup log cannot disprove a retrieved start event.', [key for key, _ in starts]))
        if no_stop:
            stops = self.index.events(services, 'stop') + self.index.events(services, 'die')
            checks.append(result('lifecycle.no_stop', CONTRADICTED if stops else INSUFFICIENT,
                                 'Retrieved stop/die events contradict this negative assertion; absent events cannot prove no stop.', [key for key, _ in stops]))
        if re.search(r'(?:ignored|handled|intercepted|trapped).*sigterm|sigterm.*(?:ignored|handled|intercepted|trapped)', text):
            checks.append(result('lifecycle.signal_handling', INSUFFICIENT, 'Signal delivery records do not establish which application handler ran.'))
        return checks

    def cause(self, claim, text, services, refs):
        checks = []
        if claim.claim_type == 'recommendation':
            return checks
        uncertain = bool(re.search(r'unknown|not (?:captured|observable|determined|identified)|cannot (?:determine|identify|establish)|no (?:direct )?evidence|not evidence of|not proof of|does not (?:prove|establish)', text))
        if re.search(r'initiator|who (?:issued|sent)|ultimate trigger|precise trigger', text) and uncertain:
            sources = self.index.of('runtime_coverage', services) or self.index.events(services)
            checks.append(result('cause.initiator_unknown', SUPPORTED if sources else INSUFFICIENT,
                                 'Acknowledge that the retrieved event schema does not identify the initiating actor or intent.',
                                 [key for key, _ in sources], require_citation=False))
        attributed = re.search(r'(?:operator|administrator|deployment|health.check|orchestrator|kubernetes|oom|out.of.memory|dns.server|network.partition).*(?:caused|killed|stopped|triggered|sent)|(?:caused by|due to|initiated by|triggered by|killed by).*(?:operator|deployment|oom|out.of.memory|dns|partition|health.check)', text)
        attributed = attributed or (claim.claim_type == 'root_cause' and re.search(r'operator|administrator|deployment|oom|dns infrastructure|network partition', text))
        if attributed and not uncertain:
            if re.search(r'oom|out.of.memory', text):
                oom = self.index.events(services, 'oom')
                checks.append(result('cause.oom', SUPPORTED if oom else INSUFFICIENT,
                                     'Exit 137 or SIGKILL alone does not prove OOM; a direct OOM/resource source is needed.', [key for key, _ in oom]))
            else:
                checks.append(result('cause.unproven_initiator', INSUFFICIENT,
                                     'The evidence does not identify this actor, deployment or infrastructure mechanism. A stop event is not an actor audit record.'))
        for attribution in re.finditer(r'\b(?:caused by|due to|initiated by|triggered by|killed by|terminated by|stopped by|because of)\s+(.+)', text):
            target = attribution[1]
            observed_mechanism = re.match(r'(?:external )?(?:kill signals?\b|sigterm\b|sigkill\b|signal\s+(?:9|15)\b|(?:the )?(?:[a-z-]+-svc )?container (?:stop|termination)\b|a stopped container\b)', target)
            if not observed_mechanism:
                checks.append(result('cause.unverified_attribution', INSUFFICIENT,
                                     'This explicit causal attribution is not established by an event that merely records a container stop.', asserted_attribution=target))
        if re.search(r'dns.*(?:symptoms?|effects?).*(?:stopped|missing|unavailable)|symptoms?.*not (?:evidence|proof).*dns', text):
            events = self.index.events(services, 'stop')
            logs = [(key, item) for key, item in self.index.of('log') if 'NameResolutionError' in item['entry'].get('message', '')]
            if events and logs:
                checks.append(result('cause.symptom_vs_mechanism', SUPPORTED,
                                     'Stopped dependency and caller lookup errors are corroborating observations; they do not prove a DNS infrastructure defect.',
                                     [key for key, _ in events + logs]))
        if re.search(r'caused|causing|led to|resulted in', text) and re.search(r'502|dependent', text):
            topology = self.index.of('topology')
            edges = topology[0][1].get('value', {}).get('services', {}) if topology else {}
            stops = self.index.events([], 'stop')
            linked, groups = [], []
            for event_id, item in stops:
                dependency = item['service']
                for caller, edge in edges.items():
                    if caller not in services or dependency not in edge.get('calls', []):
                        continue
                    failures = [(key, metric) for key, metric in self.index.metrics([caller], 'requests_total', '502')
                                if counter_summary(metric.get('datapoints', [] )).get('observed_reset_aware_increase', 0) > 0]
                    if failures:
                        linked.append(event_id)
                        linked.extend(key for key, _ in failures)
                        termination = [key for key, entry in self.index.events([dependency]) if entry['entry']['action'] in {'kill', 'stop', 'die'}]
                        caller_errors = [key for key, entry in self.index.of('log', [caller])
                                         if entry['entry'].get('level') == 'ERROR' and dependency in entry['entry'].get('message', '')]
                        groups.extend([termination, [key for key, _ in failures] + caller_errors])
                        linked.extend(termination + caller_errors)
            checks.append(result('cause.dependency_mechanism', SUPPORTED if linked else INSUFFICIENT,
                                 'A stopped dependency, recorded call edge and caller-error increase support the proximal failure chain, not the initiating actor.', linked,
                                 required_evidence_groups=groups))
        return checks

    def coverage(self, claim, text, services, refs):
        checks = []
        if claim.claim_type != 'recommendation' and re.search(r'300.*retain|retention.*300|retain.*300', text):
            checks.append(result('coverage.retrieval_is_not_retention', INSUFFICIENT,
                                 'The runtime reader tails 300 container-log lines; this does not establish Docker log-retention configuration or SQLite retention.',
                                 [key for key, _ in self.index.of('runtime_coverage', services)]))
        if 'stderr' in text:
            for key, item in self.index.of('runtime_coverage', services):
                value = item['value']
                ok = value.get('stderr_read_status') == 'ok'
                count = value.get('stderr_fallback_records_retrieved')
                if re.search(r'stderr.*(?:missing|unavailable|not (?:queried|retrieved))|without stderr|no stderr', text):
                    checks.append(result('coverage.stderr_availability', CONTRADICTED if ok else SUPPORTED,
                                         'Successful zero-record retrieval is distinct from an unavailable source.', [key], read_status=value.get('stderr_read_status'), records=count))
                elif re.search(r'zero|\b0\b', text) and 'fallback' in text:
                    checks.append(result('coverage.stderr_records', SUPPORTED if ok and count == 0 else CONTRADICTED if ok else INSUFFICIENT,
                                         'Use the explicit read status and returned fallback count.', [key], records=count))
            if not self.index.of('runtime_coverage', services):
                checks.append(result('coverage.stderr_missing', INSUFFICIENT, 'No runtime stderr retrieval status is recorded.'))
        if re.search(r'no queue loss|no logs (?:were )?lost|complete log coverage', text):
            checks.append(result('coverage.queue_loss', INSUFFICIENT, 'Zero fallback records does not establish no queue loss.'))
        if re.search(r'queue.*(?:unobservable|unknown|not measured)', text):
            checks.append(result('coverage.queue_unknown', SUPPORTED, 'Queue loss is not measured by the available log source.', require_citation=False))
        context = normalize(claim.context).lower()
        if re.search(r'300|tail limit', text + context) and re.search(r'events?.*(?:missing|unobservable|omitted|unavailable)|preceding events', text):
            checks.append(result('coverage.events_vs_log_tail', CONTRADICTED,
                                 'The 300-line tail applies to container logs, not the separately retrieved Docker event stream.',
                                 [key for key, _ in self.index.of('runtime_coverage', services)]))
        elif re.search(r'logs.*(?:last|limited to).*300 lines', text):
            ids = [key for key, item in self.index.of('runtime_coverage', services) if '300' in item['value'].get('coverage', '')]
            checks.append(result('coverage.log_tail', SUPPORTED if ids else INSUFFICIENT,
                                 'The recorded limit applies to container log lines only.', ids))
        if re.search(r'historical alerts.*(?:none|absent)|no alerts (?:during|in) the incident', text):
            checks.append(result('coverage.alert_history', INSUFFICIENT, 'The alert query is current, not historical incident alert evidence.'))
        return checks

    def recommendations(self, claim, text, services, refs):
        if claim.claim_type != 'recommendation':
            return []
        technologies = [word for word in ['kubernetes', 'consul', 'etcd', 'service mesh', 'mesh policies'] if word in text]
        profile = self.implementation
        unknown = [word for word in technologies if word not in profile.get('technologies', [])]
        probes = bool(re.search(r'(?:review|tune).*?(?:liveness|readiness|existing health.check)', text))
        if unknown or (probes and profile.get('healthchecks_configured') is False):
            if re.search(r'propose migrating|future migration|consider adopting', text):
                return [result('recommendation.new_architecture', NOT_CHECKABLE, 'Explicit architecture proposal; its benefit is not verified by this incident.', proposed=unknown)]
            return [result('recommendation.infrastructure_assumption', INSUFFICIENT,
                           'This guidance assumes infrastructure/configuration not established in the inspected deployment profile. It is not proof the technology is absent everywhere.',
                           assumptions=unknown, healthchecks_configured=profile.get('healthchecks_configured'), profile_sources=profile.get('sources', []))]
        return [result('recommendation.effectiveness', NOT_CHECKABLE,
                       'Proposed mitigation or new evidence collection is not an observed incident fact; feasibility/effectiveness needs human review.',
                       recommendation_class='proposal_in_current_scope' if profile else 'profile_unavailable')]


def basis_digest(state, implementation):
    keys = ['draft', 'logs', 'metrics', 'runtime_evidence', 'evidence_catalog', 'correlated_findings', 'hypotheses', 'start_time', 'end_time', 'error']
    return hashlib.sha256(json.dumps({'state': {k: state.get(k) for k in keys}, 'implementation': implementation},
                                     sort_keys=True, default=str).encode()).hexdigest()


def verify_postmortem_v1(state, implementation=None, include_analysis=True):
    """Return an auditable report. This function is incapable of external I/O."""
    implementation = implementation or {}
    verifier = Verifier(state, implementation)
    claims, truncated = extract_claims(state, include_analysis)
    results = [verifier.verify_claim(claim) for claim in claims]
    errors = []
    if state.get('error') or state.get('draft', '').lstrip().startswith('ERROR:'):
        errors.append('Pipeline/provider failure cannot be approved.')
    for key in ['correlated_findings', 'hypotheses']:
        if any(isinstance(item, dict) and 'error' in item for item in state.get(key, [])):
            errors.append(f'{key} contains a failed model stage.')
    if not state.get('draft', '').strip() or not claims:
        errors.append('No verifiable postmortem draft was provided.')
    if truncated:
        errors.append('Claim limit exceeded; extraction is incomplete.')
    if verifier.index.integrity_errors:
        errors.append('Evidence catalog contains identifiers inconsistent with source fingerprints.')
    coverage = []
    for key, item in verifier.index.of('metric_source_error') + verifier.index.of('log_source_error'):
        coverage.append({'evidence_id': key, 'source': item.get('service'), 'issue': 'Retrieved source is missing or errored.'})
    for key, item in verifier.index.of('runtime_coverage'):
        value = item['value']
        for source in ['events', 'stderr']:
            if value.get(source + '_read_status') != 'ok':
                coverage.append({'evidence_id': key, 'source': item.get('service'), 'issue': source + ' retrieval is not confirmed successful.'})
    draft_text = normalize(state.get('draft', '')).lower()
    for gap in coverage:
        term = 'stderr' if 'stderr' in gap['issue'] else 'event' if 'events' in gap['issue'] else 'metric|log|source|evidence'
        gap['acknowledged'] = bool(re.search(r'(?:' + term + r').{0,90}(?:missing|unavailable|not (?:retrieved|available|queried)|incomplete|failed)|(?:missing|unavailable|incomplete).{0,50}(?:' + term + ')', draft_text))
    if any(item.get('kind') == 'log_coverage' for item in verifier.index.items.values()):
        coverage.append({'source': 'queue loss', 'issue': 'Queue loss is not measured.',
                         'acknowledged': bool(re.search(r'queue.{0,50}(?:unknown|unobservable|unmeasured|not measured|not observable)|(?:unknown|unobservable|not measured).{0,30}queue', draft_text))})
    has_coverage_ack = all(gap['acknowledged'] for gap in coverage)
    if coverage and not has_coverage_ack:
        errors.append('Evidence coverage gaps, including unmeasured queue loss, are not explicitly acknowledged in the draft.')
    blocked = [i + 1 for i, value in enumerate(results) if value['blocks_approval']]
    return {'verifier_version': '1.1', 'method': 'offline deterministic rules with explicit abstention',
            'basis_digest': basis_digest(state, implementation), 'include_analysis': include_analysis,
            'counts': {status: sum(row['status'] == status for row in results) for status in STATUSES},
            'total_claims': len(results), 'claims': results, 'approval_blocked': bool(blocked or errors),
            'blocking_claim_numbers': blocked, 'gate_errors': errors, 'coverage_gaps': coverage,
            'coverage_acknowledged': has_coverage_ack, 'human_review_required': True,
            'limitations': ['Finite rule grammars do not establish general natural-language entailment.',
                           'NOT_CHECKABLE is abstention, not factual support.',
                           'Sources are bounded observations; no exact physical outage or universal absence is inferred.',
                           'No model correction is attempted; revise the saved draft explicitly and re-run the gate.']}


def verify_postmortem(state, implementation=None, include_analysis=True, *, version='2.3'):
    """Current pure verifier; legacy rules remain explicit for comparisons/history."""
    if version=='1.1':return verify_postmortem_v1(state,implementation,include_analysis)
    if version not in ('2.0','2.1','2.2','2.3'):raise ValueError('unsupported verifier version')
    from ..verification_v2 import verify
    report=verify(state,implementation,include_analysis,extraction_version=version)
    if version=='2.1':
        report['verifier_version']='2.1';report['coverage']['extraction_version']='2.1'
        report['limitations'].append('2.1 omits standalone Markdown separators/list numerals; factual rules remain 2.0. Default and historical 2.0 extraction is unchanged.')
    if version=='2.2':
        report['verifier_version']='2.2';report['rule_set_version']='2.2'
        report['coverage']['extraction_version']='2.2'
        report['limitations'].append('2.2 distinguishes investigation/coverage, detection and retained failure/recovery observations; actual physical incident boundaries remain unestablished. Legacy 2.0/2.1 remain explicit.')
    if version=='2.3':
        report['verifier_version']='2.3';report['rule_set_version']='2.3'
        report['coverage']['extraction_version']='2.3'
        report['limitations'].append('2.3 adds recomputed typed facts, exact scoped rendering and conservative factual-binding checks. Semantic completeness and real-model diagnostic quality require independent review.')
    return report
