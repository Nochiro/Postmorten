# External developer beta demonstration

This is the existing standalone Flask application, independent of the internal demo,
Docker, dashboard, provider credentials and repository SDK imports. Inference is
**SIMULATED**. There are no real provider requests or server listeners. The local
Flask test client generates normal traffic, a slow request and controlled RuntimeErrors.
Automatic detection runs the deterministic engine, collects retained evidence,
assembles a report and performs claim verification. The application checks graceful
shutdown and persisted report recovery. Short detector windows are demonstration
settings, not production defaults. Recorded status 500 here is inferred during
exception handling, not a confirmed HTTP response observed by a client.

Use Python 3.11–3.14 in a new disposable application directory. Copy exactly
`flask_app.py` and `offline_network.py` from
[examples/standalone](../../examples/standalone). Both files are needed.
Obtain them from the approved release commit, not an unrelated moving branch.
The helper prohibits external network access, DNS and provider calls while allowing
stdlib internal socketpair communication. It is a safeguard for trusted examples,
not a security sandbox for arbitrary Python code.

## Installation

Before publication, install the reviewed wheel with extras. Replace `WHEEL_PATH`
with its local filename; the candidate is not currently claimed to exist on PyPI.

```bash
python -m venv .venv
# POSIX activation; on Windows PowerShell use .venv\Scripts\Activate.ps1
. .venv/bin/activate
python -m pip install 'WHEEL_PATH[flask,engine]'
postmortem --version
python -I flask_app.py
```

After an explicitly approved production publication, substitute:

```bash
python -m pip install 'postmortem-copilot[flask,engine]==0.9.0b1'
```

For an approved TestPyPI release, download only this package from TestPyPI, then
install that wheel and dependencies using ordinary PyPI. Avoid combining package
indexes with `--extra-index-url`.

```bash
python -m pip download --no-deps --index-url https://test.pypi.org/simple/ \
  'postmortem-copilot==0.9.0b1' --dest beta-download
python -m pip install './beta-download/postmortem_copilot-0.9.0b1-py3-none-any.whl[flask,engine]'
```

## Inspect and export

The application prints JSON containing an incident ID, `simulated: true`,
`automatic: true`, `persisted_report: true`, `restart_match: true`,
`shutdown: true` and `human_review_required: true`. Replace `INCIDENT_ID` below
with that exact ID. These are execution checks, not a diagnostic accuracy score.

```bash
postmortem incidents list --storage ./flight-data
postmortem incidents inspect --storage ./flight-data --incident INCIDENT_ID
postmortem incidents result --storage ./flight-data --incident INCIDENT_ID --output report.json
postmortem incidents verification --storage ./flight-data --incident INCIDENT_ID
postmortem bundle export --storage ./flight-data --incident INCIDENT_ID --output evidence.zip --allow-partial
postmortem bundle validate --bundle evidence.zip
postmortem bundle verify --bundle evidence.zip
```

Existing reports, bundles and storage are never overwritten by this demonstration.
Use another empty directory for another run. `--allow-partial` acknowledges evidence
limitations; it does not waive verification or approve a report. Bundle verification
is offline and makes zero model calls. Integrity checks do not authenticate an
unsigned bundle's author.

Read factual observations separately from model proposals. Report assembly can
succeed while investigation remains partial and the review gate is blocked. Retained
successes do not establish complete health, recovery, customer impact or causation.
One process owns each storage directory. Real deployments must configure private
storage, resource limits, retention and shutdown explicitly; do not share a recorder
across forked application workers. See [limitations](limitations.md).
