# Installed CLI reference

`postmortem --help` and each subcommand's `--help` show the full argument contract.
Commands print JSON unless writing an explicit output; existing outputs are not
overwritten. Use private paths and inspect verification before sharing a report.

| Command | Purpose |
|---|---|
| `postmortem --version` | Installed version |
| `postmortem config validate config.json` | Validate explicit JSON; no search for .env or evidence |
| `postmortem investigate --config config.json --request request.json --output result.json` | Explicit run; fixed by default; optional `--strategy agentic` |
| `postmortem verify --state result.json --version 2.3` | Pure offline claim verification; not approval |
| `postmortem recorder status --storage DATA` | Recorder counters/status |
| `postmortem recorder events --storage DATA --limit 100` | Retained events |
| `postmortem recorder captures --storage DATA` | Captures; `inspect --incident ID` reads one |
| `postmortem recorder capture --storage DATA --service orders --incident ID` | Explicit capture; acquires writer lease |
| `postmortem incidents list --storage DATA` | Lifecycle records |
| `postmortem incidents inspect --storage DATA --incident ID` | Timeline/completion metadata |
| `postmortem incidents result --storage DATA --incident ID --output result.json` | Stored report and evidence |
| `postmortem incidents verification --storage DATA --incident ID` | Stored claim gate |
| `postmortem incidents trace --storage DATA --incident ID` | Stored investigation trace |
| `postmortem incidents worker-status --storage DATA` | Durable worker status |
| `postmortem incidents worker --storage DATA --config worker.json` | Owned worker; explicit engine/automatic config and model opt-in |
| `postmortem bundle export --storage DATA --incident ID --output evidence.zip` | Export; incomplete capture requires explicit `--allow-partial` |
| `postmortem bundle validate --bundle evidence.zip` | Unsigned integrity/structure check |
| `postmortem bundle inspect --bundle evidence.zip` | Bundle metadata and coverage |
| `postmortem bundle verify --bundle evidence.zip` | Offline current verifier |
| `postmortem bundle replay --bundle evidence.zip --mode recorded --output recorded.json` | No model; recorded output, exit 3 indicates incomplete/recorded replay |
| `postmortem bundle compare --bundle evidence.zip --output comparison.json` | Explicit bounded replay comparison |

`recorder complete/delete` mutate selected captures; `incidents retry/cancel` mutate
lifecycle records. Retry requires an explicit config and, where applicable,
`--acknowledge-duplicate-call-risk`; do not retry uncertain external calls casually.
Replay defaults to a simulated model; external model use requires both model config
and `--allow-external-model`. Read its budgets before authorizing transmission.

Exit 0 means command execution succeeded, not factual correctness. Investigation
errors generally return 1, validation/configuration errors 2 and unavailable or
explicitly incomplete operations 3. Inspect structured completion fields separately.
