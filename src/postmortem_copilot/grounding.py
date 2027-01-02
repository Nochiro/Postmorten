"""Conservative checks for factual bindings, separate from causal interpretation."""
import re

from ._pipeline.claim_verifier import SUPPORTED, CONTRADICTED, INSUFFICIENT, normalize, result
from .verification_rules import close_value
from .facts import build_incident_facts, fact_sentences


def verdict(rule, status, reason, ids=(), **details):
    return result('v2.'+rule,status,reason,ids,rule_version='2.3',**details)


def plain(text):
    return re.sub(r'\s+', ' ', re.sub(r'\b[EF][0-9a-f]{12}\b|[\[\]`*]', '', normalize(text))).strip(' .\n|-')


class Grounding:
    """Never infers cause, full-traffic impact or absence from retained samples."""
    def __init__(self, state, index):
        self.state, self.index = state, index
        self.snapshot = build_incident_facts(state, index=index)
        self.sentences = {}
        for fact,text in fact_sentences(self.snapshot):self.sentences.setdefault(plain(text),[]).append(fact)

    def canonical(self, claim, refs):
        # Match the complete paragraph/row, not an arbitrary substring. This
        # prevents a supported clock/value fragment from blessing added claims.
        candidates = self.sentences.get(plain(claim.context or claim.text))
        if not candidates: return None
        fact=next((f for f in candidates if set(f.evidence_ids)<=set(refs)),candidates[0])
        required = set(fact.evidence_ids)
        return verdict('grounding.canonical_fact', SUPPORTED if required <= set(refs) else INSUFFICIENT,
            'Exact deterministic fact text and all calculation inputs are required; scope remains bounded.',
            fact.evidence_ids, fact_id=fact.fact_id, measurement_scope=fact.scope,
            required_evidence_groups=[[eid] for eid in fact.evidence_ids])

    def checks(self, claim, refs):
        text = plain(claim.text); lower = text.lower(); checks = []
        services = [s for s in self.snapshot.services if re.search(r'(?<![\w.-])'+re.escape(s)+r'(?![\w.-])', text, re.I)]
        cited = [f for f in self.snapshot.facts if set(f.evidence_ids) & set(refs)]
        uncertain = bool(re.search(r'\bunknown\b|unresolved|not established|cannot (?:determine|establish|confirm)|not (?:measured|proven|known)|unmeasured', lower))
        tentative=uncertain or bool(re.search(r'\b(?:may|might|could|possible|plausible|unproven|hypothesis|hypothesized)\b',lower))
        proposal = bool(re.match(r'(?:collect|review|investigate|measure|consider|capture|compare|test|validate|check|propose)\b', lower))

        def fail(rule, reason, status=INSUFFICIENT, ids=refs):
            checks.append(verdict('grounding.'+rule, status, reason, ids))

        # Binding is local: a valid citation for another service/code is not support.
        bindings=[]
        for match in re.finditer(r'\b(?:HTTP\s*|status(?: code)?\s*[=:]?\s*)([1-5]\d\d(?:\s*(?:/|,|and|or)\s*[1-5]\d\d)*)\b',text,re.I):
            bindings.extend((match.start(),int(code)) for code in re.findall(r'[1-5]\d\d',match[1]))
        for position,status in bindings:
            if proposal: continue
            if len(services)>1:
                fail('http_binding','Multiple service subjects require separate locally cited status assertions.');continue
            before = text[:position]
            subjects = [(m.start(), s) for s in services for m in re.finditer(r'(?<![\w.-])'+re.escape(s)+r'(?![\w.-])', before, re.I)]
            subject = max(subjects)[1] if subjects else services[0] if len(services)==1 else None
            candidates = [f for f in cited if f.kind=='request' and (subject is None or f.service==subject)]
            if not any(f.status==status for f in candidates):
                fail('http_binding', 'The cited retained request observations do not establish this HTTP status for the asserted service.',
                     CONTRADICTED if candidates and len({f.service for f in candidates})==1 else INSUFFICIENT)
        for match in re.finditer(r'\b([A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception))\b', text):
            if proposal: continue
            candidates = [f for f in cited if f.kind=='exception' and (not services or f.service in services)]
            if len(services)>1:
                fail('exception_binding', 'Multiple service subjects require separate, locally cited exception assertions.')
            elif not any(f.exception_type==match[1] for f in candidates):
                fail('exception_binding', 'The cited observations do not establish this exception class on the asserted service.',
                     CONTRADICTED if candidates else INSUFFICIENT)
        if len(services)==1 and re.search(r'\b(?:recorded|returned|observed|experienced|emitted)\b', lower):
            events = [f for f in cited if f.kind in ('request','exception','runtime')]
            if events and not any(f.service==services[0] for f in events):
                fail('service_binding', 'Cited event belongs to a different service.', CONTRADICTED)
        if not proposal and not re.search(r'request count|error count|success count',lower) and (re.search(r'duration|latency|response time|took', lower) or re.search(r'\d\s*(?:ms|milliseconds)\b',lower)):
            for m in re.finditer(r'(?<![\w.])(-?\d+(?:\.\d+)?)\s*(ms|milliseconds|s|seconds)\b', lower):
                values = [f for f in cited if f.kind=='request' and f.duration_ms is not None and (not services or f.service in services)]
                if values and not re.search(r'mean|average|percentile|p(?:50|95|99)|total|between', lower):
                    scale = 1000 if m[2] in ('s','seconds') else 1
                    if not any(close_value(f.duration_ms,m[1],scale)[0] for f in values):
                        fail('latency_units', 'The numerical duration and units do not match the cited retained measurements.', CONTRADICTED)
        if not proposal and not re.search(r'between windows',lower) and re.search(r'failure (?:rate|fraction)|error rate',lower):
            match=re.search(r'(\d+(?:\.\d+)?)\s*(%|percent\b)',lower)
            populations=[f for f in cited if f.kind=='population' and (not services or f.service in services)]
            if not re.search(r'recorded|retained',lower):
                fail('rate_scope','A retained population does not establish a full-traffic failure rate.')
            elif match and (len(populations)!=1 or populations[0].failure_fraction is None or not close_value(populations[0].failure_fraction*100,match[1])[0]):
                fail('failure_rate','The percentage is not established by one matching retained denominator.',CONTRADICTED if len(populations)==1 else INSUFFICIENT)
        edge = re.search(r'\b([\w.-]+)\s+(?:calls|depends on)\s+([\w.-]+)', text, re.I)
        if edge and not proposal and not uncertain:
            declared = {(f.caller,f.callee) for f in cited if f.kind=='dependency'}
            if (edge[1],edge[2]) not in declared:
                fail('dependency_direction', 'The asserted call direction is not the cited declared dependency direction.',
                     CONTRADICTED if (edge[2],edge[1]) in declared else INSUFFICIENT)
        if not tentative and not proposal and re.search(r'propagat|spread (?:to|from)|cascad', lower):
            fail('propagation', 'A declared call edge and temporal co-occurrence do not establish failure propagation.')
        if not uncertain and not proposal and re.search(r'\boutage\b|customer.{0,40}(?:impact|affected|fail|disrupt)|(?:all|every|most) (?:users|clients|requests)|(?:users|clients).{0,30}(?:impact|affected|disrupt)|no (?:business|customer|user|client).{0,15}impact', lower):
            fail('impact', 'Retained telemetry does not establish customer impact, universal absence of impact or a physical outage.')
        if not uncertain and not proposal and re.search(r'\b(?:healthy|unhealthy|resolved|restored|recovered|recovery complete)\b', lower):
            fail('recovery_health', 'Individual successes or lower timings do not establish service health, complete recovery or physical incident end.')
        if not tentative and not proposal and re.search(r'\b(?:caused|causes|causing|led to|resulted in|due to|because|root cause (?:was|is))\b', lower):
            fail('causality', 'Topology, timing and model explanations are insufficient to establish an initiating cause.')
        return checks
