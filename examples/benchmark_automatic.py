"""Independent installed-SDK automatic demonstration; requires explicit live opt-in."""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import time
from flask import Flask
from postmortem_copilot import Copilot,AutomaticSettings,InvestigationEngine
from postmortem_copilot.automatic import automatic_config,AutomaticWorker
from postmortem_copilot.config import LLMSettings
from postmortem_copilot.bundles import load_bundle,verify_bundle
from eval.benchmark.budget import Ledger
from eval.benchmark.model import BudgetGroq
from eval.benchmark.safety import free_tier


def main():
    p=argparse.ArgumentParser();p.add_argument('--ledger',type=Path,required=True);p.add_argument('--account',type=Path,required=True);p.add_argument('--live',action='store_true');a=p.parse_args()
    if not a.live:raise ValueError('real automatic demonstration requires --live')
    free_tier(a.account)
    if Path('storage').exists() or Path('incident.zip').exists():raise ValueError('use empty disposable application directory')
    with sqlite3.connect(a.ledger) as db:identity=db.execute("SELECT value FROM metadata WHERE key='identity'").fetchone()[0]
    ledger=Ledger(a.ledger,identity=identity);run='automatic-real-v1'
    if ledger.start_run(run):raise ValueError('automatic demonstration already exists; no automatic replay')
    cp=Copilot('service-a','storage');app=Flask(__name__);app.testing=False;app.logger.disabled=True;cp.instrument(app)
    settings=AutomaticSettings(automatic_model=True,window_seconds=.2,poll_seconds=.02,min_samples=3,consecutive=1,recovery_consecutive=2,pre_seconds=.5,post_seconds=.1,deadline_seconds=.8,settling_seconds=.05,quiet_seconds=.2,correlation_seconds=5,cooldown_seconds=10,global_investigations=1,creation_limit=1,max_active=1,investigation_timeout=180)
    cfg=automatic_config(cp.service_name,cp.recorder.storage);cfg.llm=LLMSettings(mode='groq',model='openai/gpt-oss-120b',timeout_seconds=90);cfg.investigation.strategy='fixed';cfg.investigation.initial_records=1;cfg.investigation.deadline_seconds=180;cfg.investigation.context_bytes=8192;cfg.investigation.per_call_output_tokens=2048;cfg.investigation.max_model_calls=6
    auto=cp.enable_automatic_investigation(settings,config=cfg,embedded_worker=False);worker=AutomaticWorker(auto.store,cfg,settings,engine=InvestigationEngine(cfg,model=BudgetGroq(ledger,run)));worker.start()
    @app.get('/v1')
    def endpoint():return {'ok':True}
    @app.get('/v2')
    def failed():raise RuntimeError('disposable automatic failure')
    record=None
    try:
        client=app.test_client()
        for _ in range(5):client.get('/v1');time.sleep(.03)
        for _ in range(3):
            try:client.get('/v2')
            except RuntimeError:pass
            time.sleep(.03)
        deadline=time.monotonic()+190
        while time.monotonic()<deadline:
            rows=cp.incidents()
            if rows and rows[0]['state'] in ('completed','failed'):record=rows[0];break
            client.get('/v1');time.sleep(.05)
        if not record:raise ValueError('automatic demonstration deadline')
        manifest=cp.export_bundle(record['id'],'incident.zip',allow_partial=record['state']!='completed')
        result=dict(automatic_state=record['state'],actual_telemetry=True,simulated_model=False,manual_primary_investigations=0,export_before_shutdown=True,corpus_id=manifest['corpus_id'],result=record.get('result'),accounting=ledger.summary(run))
    finally:
        assert worker.close();assert cp.close()
    checked=verify_bundle(load_bundle('incident.zip'));result['offline_after_shutdown']=True;result['offline_model_calls']=checked['model_calls'];result['offline_counts']=checked['new_verdicts'];result['bundle_sha256']=hashlib.sha256(Path('incident.zip').read_bytes()).hexdigest()
    ledger.finish_run(run,record['state'],result);Path('automatic-result.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k not in ('result','accounting')}))


if __name__=='__main__':main()
