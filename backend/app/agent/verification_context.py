"""Read local implementation metadata; never start processes or contact services."""
import hashlib
from pathlib import Path


def read_implementation_context(root=None):
    import yaml
    root = Path(root) if root is not None else Path(__file__).resolve().parents[3]
    path = root / 'docker-compose.yml'
    if not path.is_file():
        return {'technologies': [], 'healthchecks_configured': None, 'sources': [],
                'limitations': ['No saved/local Compose inventory was provided.']}
    data = path.read_bytes()
    try:
        compose = yaml.safe_load(data) or {}
        services = compose.get('services', {})
    except (ValueError, yaml.YAMLError, AttributeError) as exc:
        return {'technologies': [], 'healthchecks_configured': None, 'sources': [], 'error': str(exc)}
    technologies = ['docker', 'docker compose']
    for name in ['prometheus', 'grafana', 'redis', 'consul', 'etcd']:
        if any(name in str(config.get('image', '')) or name == service for service, config in services.items()):
            technologies.append(name)
    return {'technologies': technologies, 'deployment_platform': 'docker_compose',
            'services': sorted(services), 'healthchecks_configured': any('healthcheck' in v for v in services.values()),
            'sources': [{'path': 'docker-compose.yml', 'sha256': hashlib.sha256(data).hexdigest()}],
            'limitations': ['This inventory describes this project, not infrastructure outside the repository.']}
