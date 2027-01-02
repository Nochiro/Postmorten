# Independent application examples

These apps use only the installed SDK, Flask or FastAPI/HTTPX, and the optional
engine dependency. They do not import the internal demo or repository backend.
Install the built wheel with `[flask,fastapi,engine]`, copy one app to an empty
disposable directory, and run `python -I flask_app.py` or `python -I fastapi_app.py`.

Automatic model execution is explicitly enabled with a SIMULATED deterministic
model. An audit hook denies network operations. All data is disposable. Each app
records success, failure and latency, waits for an automatic report, closes and
reopens storage. A recorded exception status is not proof of a client response.

The installed acceptance runner additionally uses the installed CLI to inspect
results and verification, export an explicitly partial-capable bundle and verify
its integrity and claims. Production users must choose their own detector windows,
privacy policies, retention and resource limits; the sub-second settings here are
for a bounded local demonstration only.

The standalone app also needs `offline_network.py` beside it. The installed
acceptance controller copies this helper explicitly. It permits only the standard
library socketpair's private loopback endpoints needed by asyncio on Windows;
ordinary loopback/external connections, DNS and datagrams remain blocked. This
is a safeguard for trusted examples, not a sandbox for untrusted Python code.
