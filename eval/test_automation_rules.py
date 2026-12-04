"""Build promtool's deterministic input-series tests from the actual rule file."""
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parents[1]


def cases(rule_file='/dev/stdin'):
    rules = yaml.safe_load((ROOT / 'infra/prometheus/alert-rules.yml').read_text())['groups'][0]['rules']
    def expected(name, service):
        rule = next(r for r in rules if r['alert'] == name)
        return {'exp_labels': {'job': service, 'service': service, 'cluster': 'recovery',
                               'incident_family': 'demo-checkout', 'severity': rule['labels']['severity']},
                'exp_annotations': {k: v.replace('{{ $labels.job }}', service) for k, v in rule['annotations'].items()}}
    return {'rule_files': [rule_file], 'evaluation_interval': '5s', 'tests': [
        {'name': 'service-down-and-resolution', 'interval': '5s',
         'input_series': [{'series': 'up{job="cart-svc"}', 'values': '1x3 0x6 1x10'}],
         'alert_rule_test': [
             {'eval_time': '25s', 'alertname': 'DemoServiceDown', 'exp_alerts': []},
             {'eval_time': '35s', 'alertname': 'DemoServiceDown', 'exp_alerts': [expected('DemoServiceDown', 'cart-svc')]},
             {'eval_time': '60s', 'alertname': 'DemoServiceDown', 'exp_alerts': []}]},
        {'name': 'sustained-5xx-and-latency', 'interval': '5s', 'input_series': [
            {'series': 'frontend_requests_total{job="frontend-svc",http_status="502",endpoint="home"}', 'values': '0+5x20'},
            {'series': 'frontend_requests_total{job="frontend-svc",http_status="200",endpoint="home"}', 'values': '0+1x20'},
            {'series': 'frontend_request_duration_seconds_sum{job="frontend-svc",endpoint="home"}', 'values': '0+12x20'},
            {'series': 'frontend_request_duration_seconds_count{job="frontend-svc",endpoint="home"}', 'values': '0+6x20'}],
         'alert_rule_test': [
            {'eval_time': '45s', 'alertname': 'DemoHigh5xx', 'exp_alerts': [expected('DemoHigh5xx', 'frontend-svc')]},
            {'eval_time': '45s', 'alertname': 'DemoHighLatency', 'exp_alerts': [expected('DemoHighLatency', 'frontend-svc')]}]},
        {'name': 'healthy-and-low-volume-do-not-fire', 'interval': '5s', 'input_series': [
            {'series': 'up{job="cart-svc"}', 'values': '1x20'},
            {'series': 'cart_requests_total{job="cart-svc",http_status="500",endpoint="get_cart"}', 'values': '0x20'},
            {'series': 'cart_requests_total{job="cart-svc",http_status="200",endpoint="get_cart"}', 'values': '0+2x20'},
            {'series': 'cart_request_duration_seconds_sum{job="cart-svc",endpoint="get_cart"}', 'values': '0+0.02x20'},
            {'series': 'cart_request_duration_seconds_count{job="cart-svc",endpoint="get_cart"}', 'values': '0+2x20'}],
         'alert_rule_test': [{'eval_time': '45s', 'alertname': name, 'exp_alerts': []}
                             for name in ('DemoServiceDown', 'DemoHigh5xx', 'DemoHighLatency')]}
    ]}


if __name__ == '__main__':
    print(yaml.safe_dump(cases(), sort_keys=False))
