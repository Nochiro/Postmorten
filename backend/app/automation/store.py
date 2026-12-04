"""Separate control-plane SQLite database. Never opens the application log DB.

Short transactions serialize deliveries; alert identity includes startsAt, so a
new outage with the same fingerprint becomes a new episode after finalization.
"""
import hashlib
import json
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path


class IncidentStore:
    def __init__(self, path, settling_seconds=20):
        requested = Path(path)
        if requested.is_symlink() or (requested.exists() and requested.stat().st_nlink != 1):
            raise ValueError('automatic store must not alias another file')
        self.path = requested.resolve()
        # Constrain the filename to prevent accidentally targeting log/evidence DBs.
        if self.path.name != 'automatic_incidents.sqlite3':
            raise ValueError('automatic store must be named automatic_incidents.sqlite3')
        if self.path.exists() and self.path.is_symlink():
            raise ValueError('automatic store must not be a symlink')
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.settling_seconds = settling_seconds
        with self.transaction() as db:
            db.execute('CREATE TABLE IF NOT EXISTS incidents (id TEXT PRIMARY KEY, body TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS identities (identity TEXT PRIMARY KEY, incident_id TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS deliveries (digest TEXT PRIMARY KEY, body TEXT NOT NULL)')

    @contextmanager
    def transaction(self):
        db = sqlite3.connect(self.path, timeout=.2)
        try:
            db.execute('BEGIN IMMEDIATE')
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def all(self):
        with self.transaction() as db:
            return [json.loads(row[0]) for row in db.execute('SELECT body FROM incidents ORDER BY rowid')]

    def get(self, incident_id):
        with self.transaction() as db:
            row = db.execute('SELECT body FROM incidents WHERE id=?', (incident_id,)).fetchone()
            return json.loads(row[0]) if row else None

    @staticmethod
    def _save(db, record):
        db.execute('INSERT OR REPLACE INTO incidents VALUES (?,?)', (record['incident_id'], json.dumps(record)))

    def update(self, incident_id, values, expected_version=None):
        with self.transaction() as db:
            record = json.loads(db.execute('SELECT body FROM incidents WHERE id=?', (incident_id,)).fetchone()[0])
            if expected_version is not None and expected_version != record['version']:
                values = {'generation_status': 'failed', 'result': {
                    'review_status': 'blocked', 'error': 'Alerts changed during generation; stale draft withheld.',
                    'claim_verification': {'approval_blocked': True, 'gate_errors': ['Evidence snapshot became stale.']}}}
            record.update(values)
            self._save(db, record)
            return record

    def receive(self, payload, now):
        normalized = payload.model_dump(mode='json')
        digest = hashlib.sha256(json.dumps(normalized, sort_keys=True).encode()).hexdigest()
        with self.transaction() as db:
            prior = db.execute('SELECT body FROM deliveries WHERE digest=?', (digest,)).fetchone()
            if prior:
                answer = json.loads(prior[0])
                answer['deliveries'] += 1
                db.execute('UPDATE deliveries SET body=? WHERE digest=?', (json.dumps(answer), digest))
                return {**answer, 'duplicate': True}
            touched = set()
            for alert in normalized['alerts']:
                identity = alert['fingerprint'] + ':' + alert['startsAt']
                scope = alert['labels']['cluster'] + ':' + alert['labels']['incident_family']
                linked = db.execute('SELECT incident_id FROM identities WHERE identity=?', (identity,)).fetchone()
                record = None
                if linked:
                    record = json.loads(db.execute('SELECT body FROM incidents WHERE id=?', linked).fetchone()[0])
                else:
                    candidates = [json.loads(row[0]) for row in db.execute('SELECT body FROM incidents ORDER BY rowid DESC')]
                    record = next((r for r in candidates if r['scope'] == scope and
                                   r['generation_status'] in {'pending', 'running'}), None)
                if record is None:
                    record = {'incident_id': 'auto-' + uuid.uuid4().hex[:16], 'scope': scope,
                              'created_at': now, 'updated_at': now, 'version': 0, 'alerts': {},
                              'initial_status': 'pending', 'initial_evidence': None,
                              'generation_status': 'pending', 'result': None}
                previous = record['alerts'].get(identity)
                # A delayed firing retry must not reopen an already resolved alert.
                if previous and previous['status'] == 'resolved' and alert['status'] == 'firing':
                    alert = previous
                if previous != alert:
                    record['alerts'][identity] = alert
                    record['version'] += 1
                    record['updated_at'] = now
                    active = any(a['status'] == 'firing' for a in record['alerts'].values())
                    record['lifecycle'] = 'firing' if active else 'resolved'
                    record['finalize_after'] = None if active else now + self.settling_seconds
                    if record['generation_status'] == 'complete':
                        record['generation_status'] = 'failed'
                        record['result'] = {'review_status': 'blocked', 'error': 'Late alert updated finalized evidence.',
                                            'claim_verification': {'approval_blocked': True, 'gate_errors': ['Late evidence requires review.']}}
                self._save(db, record)
                db.execute('INSERT OR IGNORE INTO identities VALUES (?,?)', (identity, record['incident_id']))
                touched.add(record['incident_id'])
            answer = {'incident_ids': sorted(touched), 'duplicate': False, 'deliveries': 1, 'received_at': now, 'status': 'accepted'}
            db.execute('INSERT INTO deliveries VALUES (?,?)', (digest, json.dumps(answer)))
            return answer
