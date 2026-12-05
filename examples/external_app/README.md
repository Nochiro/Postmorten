# Independent offline application

This example registers `payments-api` and `ledger-worker`, not the Flask demo
services. All evidence and model responses are SIMULATED. Runtime evidence is
explicitly disabled; it remains unknown rather than proof of no container events.

After installing a built wheel with `[engine,mcp]`, copy this directory outside the
repository and run:

```bash
postmortem config validate config.json
postmortem investigate --config config.json --request request.json --output result.json
python investigate.py
```

Choose a new output path. Both interfaces execute the real LangGraph investigation
and deterministic claim verifier. A blocked review is expected for unavailable
runtime evidence and unverified claims; no generation result grants approval.
Neither command contacts Groq, starts a server, invokes Docker, submits a live
incident or requires private evidence. This proves offline portable functionality,
not a production integration, diagnostic accuracy benchmark or PyPI publication.
