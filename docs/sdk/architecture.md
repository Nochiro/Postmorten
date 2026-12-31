# Architecture

```mermaid
flowchart LR
  A[Application / Copilot] --> B[Bounded local recorder]
  B --> C[Capture and durable lifecycle]
  C --> D[Authorized evidence collection]
  D --> E[Deterministic observations and citations]
  D --> F[Optional bounded model investigation]
  F --> G[Proposals and unresolved hypotheses]
  E --> H[Programmatic report assembly]
  G --> I[Claim verification and quarantine]
  I --> H
  H --> J[Stored report and portable bundle]
  J --> K[Mandatory human review]
```

The SDK is under `src/postmortem_copilot`; public imports have no application
startup side effects. Core Pydantic configuration and recorder code do not require
a framework, Docker, MCP, LangGraph or Groq. Fixed investigations use optional
LangGraph; agentic investigations use bounded authorized tools. Fixed remains the
default. Both retain verification and human review.

Canonical evidence identifiers, recorded populations, source status and model
proposals are separate structures. Native model-contribution responses do not own
the factual report. Failed or rejected model contributions can still produce a
useful report from available facts, with explicit incompleteness. Legacy simulated
adapters are labelled simulated and are not live diagnostic quality evidence.

One process owns each recorder and one worker lease owns its jobs. SQLite storage
is local and bounded. Request hooks enqueue local observations; model work happens
outside the application request. Thread failure/storage pressure must be inspected
through counters and lifecycle status. Portable bundles are bounded unsigned
archives with integrity validation; replay is isolated from original stores.
The optional HTTP/dashboard and development evaluation infrastructure are not
part of the wheel.
