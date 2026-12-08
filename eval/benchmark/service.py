"""Owned loopback-only dependency service, launched only by the corpus controller."""
import argparse
import json
from pathlib import Path
import signal
import time
from flask import Flask
from werkzeug.serving import make_server
from postmortem_copilot import Copilot


def main():
    p=argparse.ArgumentParser();p.add_argument('--directory',type=Path,required=True);p.add_argument('--port',type=int,default=0);a=p.parse_args()
    app=Flask(__name__);cp=Copilot('service-b',a.directory/'telemetry');cp.instrument(app)
    @app.get('/v1')
    def request():
        mode=json.loads((a.directory/'control.json').read_text());time.sleep(mode.get('delay',0))
        return {'ok':mode.get('status',200)==200},mode.get('status',200)
    server=make_server('127.0.0.1',a.port,app,threaded=True)
    (a.directory/'port.json').write_text(json.dumps({'port':server.server_port}))
    def stop(signum,frame):raise SystemExit(0)
    signal.signal(signal.SIGTERM,stop)
    try:server.serve_forever(poll_interval=.01)
    finally:server.server_close();cp.close()


if __name__=='__main__':main()
