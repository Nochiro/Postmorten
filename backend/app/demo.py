"""Explicit legacy demo integration. Repository paths/project names live only here."""
import os
from pathlib import Path
from ._package import ensure_package
ensure_package()
from postmortem_copilot.config import CopilotConfig, Service, load_config


def compatibility_config():
    filename = os.getenv('POSTMORTEM_CONFIG_FILE')
    if filename:
        return load_config(filename)
    root = Path(__file__).resolve().parents[2]
    project = 'postmortem-copilot-recovery-20261115'
    names = ['cart-svc', 'frontend-svc', 'checkout-svc']
    services = [Service(name=name, dependencies=[] if name == 'cart-svc' else ['cart-svc'],
        metrics={**{suffix: name.removesuffix('-svc') + '_' + suffix for suffix in ['requests_total','request_duration_seconds_sum','request_duration_seconds_count']}, 'up': 'up'},
        runtime={'container': project + '-' + name + '-1'}) for name in names]
    return CopilotConfig(services=services, limits={'max_services':3},
        evidence={'logs':'sqlite','sqlite_path':str(root/'demo-services/log-data/shared_logs.db'),
                  'metrics':'prometheus','alerts':'prometheus','prometheus_url':'http://localhost:9090',
                  'runtime':'docker','docker_project':project}, mcp={'enabled':True},
        alert_names=['DemoServiceDown','DemoHigh5xx','DemoHighLatency'],
        alert_scope={'cluster':'recovery','incident_family':'demo-checkout'})


def evidence_policy():
    if os.getenv('POSTMORTEM_CONFIG_FILE'):
        return {}
    result = {}
    def add(kind, value): result[kind] = value
    add('metric_collection',{'scrape_interval_seconds':5,'availability_query_step_seconds':5,
                             'counter_query_step_seconds':15,'meaning':'Configured demo scrape/query intervals; event timestamps can be more precise.'})
    add('request_routes',{'value':{
        'frontend-svc':{'home':'GET /','outbound_dependency':'GET cart-svc:/cart','dependency_failure_response':'HTTP 502, JSON error: could not load cart'},
        'checkout-svc':{'checkout':'POST /checkout','outbound_dependency':'GET cart-svc:/cart','dependency_failure_response':'HTTP 502, JSON error: could not reach cart service'},
        'cart-svc':{'get_cart':'GET /cart','add_item':'POST /cart/add'}},
        'meaning':'Verified Flask routes. DNS exception text is in server logs, not the generic HTTP error body. Caller 502 counters describe failures of their home/checkout routes.'})
    return result


def legacy_state(state):
    return state if 'evidence_policy' in state else {**state, 'evidence_policy': evidence_policy()}
