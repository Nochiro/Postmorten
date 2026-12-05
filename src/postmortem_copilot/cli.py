"""Installed CLI. No server/stack startup or investigation on import."""
import argparse
import json
from pathlib import Path
from . import __version__
from .config import load_config
from pydantic import ValidationError


def main(argv=None):
    parser = argparse.ArgumentParser(prog='postmortem')
    parser.add_argument('--version', action='version', version=__version__)
    commands = parser.add_subparsers(dest='command', required=True)
    config = commands.add_parser('config'); sub = config.add_subparsers(dest='action', required=True)
    validate = sub.add_parser('validate'); validate.add_argument('path', type=Path)
    investigate = commands.add_parser('investigate')
    investigate.add_argument('--config', type=Path, required=True)
    investigate.add_argument('--request', type=Path, required=True)
    investigate.add_argument('--output', type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == 'config':
            value = load_config(args.path)
            print(json.dumps({'valid':True, 'services':[service.name for service in value.services]})); return 0
        from .engine import InvestigationEngine
        value = load_config(args.config)
        engine = InvestigationEngine(value)
        request = json.loads(args.request.read_text())
        validated = engine.validate(request)
        output = args.output
        if output is None and value.storage.results_directory is not None:
            output = value.storage.results_directory / (validated.incident_id + '.json')
        if output is not None and output.exists(): raise ValueError('output exists; select a new file')
        if output is not None and args.output is None:
            output.parent.mkdir(parents=True, exist_ok=True)
        result = engine.investigate(request)
        serialized = json.dumps(result, indent=2, default=str)
        if output:
            with output.open('x') as handle: handle.write(serialized + '\n')
        if args.output is None: print(serialized)
        return 1 if result.get('error') else 0
    except ValidationError as exc:
        errors = exc.errors(include_input=False, include_context=False, include_url=False)
        message = '; '.join('.'.join(map(str, error['loc'])) + ': ' + error['msg'] for error in errors)
        parser.exit(2, 'Configuration/investigation validation: ' + message + '\n')
    except (ValueError, OSError, ImportError) as exc:
        # Do not reflect secret-bearing exception values/provider responses.
        parser.exit(2, f'Configuration/investigation error ({type(exc).__name__}); check explicit paths/new output files and install required extras [engine,mcp,groq,http].\n')


if __name__ == '__main__': raise SystemExit(main())
