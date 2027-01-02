"""Run outside the repo using the installed wheel; evidence and model are SIMULATED."""
import json
from pathlib import Path
from postmortem_copilot import InvestigationEngine, load_config

base = Path(__file__).resolve().parent
config = load_config(base / 'config.json')
result = InvestigationEngine(config).investigate(json.loads((base / 'request.json').read_text()))
assert result['draft'] and result['claim_verification']['human_review_required']
assert result['review_status'] in {'blocked', 'needs_review'}
assert result['model_metadata']['simulated']
print(json.dumps(result, indent=2))
