# Phase 10 — public beta release preparation

Date: 2027-01-02 UTC. Status: **integration and publication materials prepared;
human acceptance and publication authorization pending**. The validated SDK is
frozen. No new functionality, SDK changes, investigation experiments or frontend
changes are included. Structured evidence: [phase10-results.json](phase10-results.json).

## 1. Validated release baseline

Release candidate: `0df0b15dc867e9b805c217d7e0c3cb324a8b345b`, `dev/phase9`.
GitHub's public run and jobs APIs independently confirm
[SDK offline acceptance #5](https://github.com/Nochiro/Postmorten/actions/runs/53264417137)
(run ID `53264417137`) completed successfully for that exact SHA:

| Jobs | Passed |
|---|---|
| Guarded regression, Python 3.11 / 3.12 / 3.13 / 3.14 | 4/4 |
| Installed applications, Ubuntu / Windows × Python 3.11–3.14 | 8/8 |
| Distribution build | 1/1 |
| Dependency audit | 1/1 |
| Total | **14/14** |

The recorded local baseline remains 713 regression tests, 15 complete installed
acceptance runs including six CPU-loaded runs, and 8,375 protected files unchanged.
Those tests were not rerun as a new stress campaign. Earlier CI failures and
benchmark outcomes remain unchanged. Historical Windows 3.14's original read
exception remains unrecoverable; the later passing matrix does not reconstruct it.
See [Phase 9 concurrency analysis](phase9-concurrency.md).

Human acceptance remains distinct from these technical results. The Phase 8E
full reports retain factual exceptions and source-truncation observations omitted
from the worksheet excerpts. All model explanations in the three focused live
contributions were quarantined; the two full investigations remained partial.
This task neither changes those classifications nor establishes improved real-model
root-cause accuracy. See [Phase 8E acceptance](phase8e-acceptance.md).

## 2. Final version and metadata

Retain **`postmortem-copilot==0.9.0b1`**, confirmed by the version source, README,
changelog, built metadata and installed CLI. It follows the 0.8.0 → 0.8.1 development
history; there is no version reset or claim of earlier public PyPI releases.
Namespace: `postmortem_copilot`; command: `postmortem`; Python: `>=3.11`.
Core dependency remains Pydantic; framework, engine, evidence, MCP, Groq and HTTP
extras remain optional. `pyproject.toml` and all **52 SDK modules are byte-identical**
to the validated commit. Fixed remains the default strategy.

MIT licensing and the approved copyright holder, Parth Ramesh Mokashi, are retained.
The wheel includes LICENSE and THIRD_PARTY_NOTICES.md; dependencies are not vendored
or relicensed. Existing third-party notices remain applicable. No model-provider
endorsement is implied.

Read-only checks on this date returned HTTP 404 from the
[PyPI JSON endpoint](https://pypi.org/pypi/postmortem-copilot/json),
[PyPI simple endpoint](https://pypi.org/simple/postmortem-copilot/) and
[TestPyPI JSON endpoint](https://test.pypi.org/pypi/postmortem-copilot/json).
There is no visible project at those endpoints. **This is not a reservation or a
guarantee that the name will be accepted**; recheck before authorized registration.
No name, credentials, publisher or upload was created by this task.

## 3. Git consolidation

Fresh `origin/main`: `84e5db66cfaf7bfd74f9c313d64dc48525d8389e`, the merge of PR #1
from Phase 2A. Merge base with the release candidate is
`68f023c978f7b2d58f031c4f93d76c363d8de614`.

Created **`dev/phase10` from fresh `origin/main`**, then prepared a normal
non-fast-forward merge of `dev/phase9`. The merge had no conflicts and its initial
index matched the validated development tree exactly. Phase 2A was already present
and was not cherry-picked or duplicated. All **19** development commits not already
reachable from main retain their identities and ancestry through the merge.
There is no squash, rebase, force-push, reset or rewritten history.

The integration checkpoint has two parents: the fresh main SHA above and the
validated Phase 9 SHA. Its additional Phase 10 inventory is exactly:

1. `README.md` — current CI scope and external demonstration link.
2. `CHANGELOG.md` — candidate reliability fixes and actual hosted status.
3. `docs/release/publish.yml.example` — inactive, explicitly gated publication template.
4. `docs/sdk/beta-demo.md` — installed external demonstration and inspection commands.
5. `docs/phase10-human-review.md` — blank human acceptance/decision instructions.
6. `docs/phase10.md` — this release preparation record.
7. `docs/phase10-results.json` — exact baseline, checks and artifact identities.

All earlier implementation, tests and historical reports are incorporated by their
original commits. The original dirty worktree is neither checked out, reset,
stashed nor cleaned. Its status is compared against the initial snapshot. The
original main branch remains untouched; this integration is local and unpushed.

## 4. Final publication safety

The scan covers the complete proposed tracked repository and reachable public Git
history, not only the new files, plus wheel/sdist contents. It checks credential
patterns, private keys, filesystem paths, sensitive artifact filenames and database/
archive signatures. Findings were inspected without printing potential secrets:

- `.env.example` contains an empty provider-key placeholder. An initial assignment
  pattern crossed a newline into the following model setting; this was a scanner
  false positive, not a key. No actual `.env` is tracked.
- Privacy regression tests deliberately contain fictitious `/home/example`,
  `/home/alice` and `/home/private` paths and synthetic credentials. They verify
  redaction, do not identify the operator's filesystem and remain intact.
- The tracked cart-crash fixture is explicitly synthetic. Other checked-in benchmark
  summaries are sanitized historical results; original evidence, ledgers, databases,
  backups and review archives remain excluded. No real incident population was
  promoted into a public fixture.
- No live key, private key, personal machine path, SQLite database, runtime backup
  or generated archive was identified in the scanned tree/history. Pattern scans
  are not a mathematical proof that arbitrary secrets cannot exist.

Whitespace checks pass for the seven new preparation files. The whole integration
diff also surfaces pre-existing CRLF-as-whitespace warnings in the two Phase 8D
blank review CSVs and an extra final blank line in the Phase 8E worksheet. Those
three historical files remain byte-identical to Phase 9; they are not publication
defects and were deliberately not reformatted. No whitespace policy was relaxed.

Distribution allowlists, credential/path scans and Twine metadata validation pass.
Only SDK modules, metadata and licenses enter the wheel. The sdist adds approved
SDK documentation and standalone examples; it excludes the backend, dashboard,
internal demo, evaluation datasets, runtime captures and historical phase reports.

The protected-file manifest now includes 9,568 existing files, including the prior
8,375 and the completed Phase 9 runtime evidence. Zero protected-file changes are
required. Original databases, backups, containers and running processes are not
touched. The independent human packet remains local and excluded from Git/PyPI.

## 5. Human acceptance checklist

Use [the concise human review instructions](phase10-human-review.md). The local
`.runtime/phase10/human-review.zip` contains the existing R1–R4 full reports, exact
citations, acquired/frozen evidence and blank ratings. Eighteen retained members
are byte-identical to the old packet. Scenario-specific expected findings from the
old rubric are kept out of the evidence-first packet; the operator answer key is
separate. No new benchmark corpus or model calls were generated.

Automated packet integrity checks resolve all full-report E references: R1 37,
R2 31, R3 6 and R4 9. That is citation integrity, not factual correctness or a human
score. Counts must be checked against the complete canonical populations.

An actual reviewer must assess facts, material omissions, service attribution,
numbers/times, causal overclaims, uncertainty and usefulness; record exact blocking
quotes and E identifiers; then fill the explicit **approve bounded beta / reject /
defer** decision, scope, reviewer and date. All entries remain blank. Unsupported
material assertions presented as confirmed findings block acceptance. An honestly
partial report or unresolved initiating cause alone does not require rejection.
Human approval does not authorize publication automatically.

## 6. Prepared artifacts and validation

Candidate files are local at `.runtime/phase10/dist/`; hashes are also recorded in
`.runtime/phase10/SHA256SUMS` and the structured results:

| Artifact | SHA256 |
|---|---|
| `postmortem_copilot-0.9.0b1-py3-none-any.whl` | `5e6e74f2420a5839d555dfa6b242a788e8584eae4d36976198bd199a3cf405df` |
| `postmortem_copilot-0.9.0b1.tar.gz` | `59b6db215e1de94f9d387a5806ce9eed1413b48cf3831cb31c208166998fcabb` |

Both build successfully and pass Twine and distribution safety checks. All 52 SDK
modules match baseline source, the wheel, sdist and two new clean installations
byte for byte. SDK documentation matches the sdist. Clean core-only and
Flask/FastAPI installed acceptance pass on Linux Python 3.11.15, including installed
CLI inspection, evidence references, portable bundle integrity/verification and
shutdown. The application tests use simulated inference with an offline network
guard; real provider requests are zero. Optional dependencies remain absent from
the minimal installation. Dependency consistency checks pass.

Seventeen offline checks exercise the inactive publication template's manual-only
trigger, explicit repository gate, main/SHA/job checks, protected environment,
pinned actions and artifact identity. Wrong approval text, mismatched commits,
wrong branch, failed/missing jobs and altered artifacts are rejected. These mock
fixtures are not a real upload, actual main CI or human approval. Existing 14-job
CI is unchanged. The full historical stress suite was not repeated because SDK
and regression source are unchanged.

These are preparation artifacts, not signed public releases. Future builds can
have different archive hashes; the publication reviewer must approve the exact
future artifacts and provenance, not infer identity from a version string alone.

## 7. Exact publishing configuration — future approval only

The prepared template remains at `docs/release/publish.yml.example`, outside
`.github/workflows`. **It cannot run now.** It has no push, PR, tag or release
trigger. Its manual job also requires `PUBLICATION_ENABLED=true`, dispatch from
main, typed destination/version confirmation and successful 14-job CI for the
exact dispatched main SHA. Only the protected upload job receives OIDC permission.
No long-lived PyPI token is needed. The official PyPA action's full commit pin was
rechecked against its public release ref.

After separate explicit authorization:

1. Complete the human decision; review this checkpoint and PR; obtain approval to
   merge via a normal merge commit. Execute the full matrix on resulting main.
   The old successful development run cannot satisfy the template's new-main SHA gate.
2. Approve package-name registration and publisher setup. Use separate PyPI and
   TestPyPI accounts/settings with 2FA. Create pending publishers only if the
   project is still absent, otherwise use the verified owner account's existing
   project. Project name: `postmortem-copilot`; owner: `Nochiro`; repository:
   `Postmorten`; workflow filename: **`publish.yml`**. TestPyPI environment:
   **`testpypi`**; production environment: **`pypi`**. The publisher must match each
   workflow environment exactly. No account or namespace is created by preparation.
3. Configure those two GitHub environments with real required reviewers and
   deployment restricted to main. Prevent self-review when a separate reviewer
   is available; do not silently proceed without the agreed approval controls.
   Do not create personal access tokens or API-key secrets for publishing.
4. Obtain explicit workflow-activation approval. Copy the reviewed template to
   `.github/workflows/publish.yml` in a separately reviewed change, merge only with
   approval, and set `PUBLICATION_ENABLED=true` only after controls are verified.
   This task does not change repository settings or activate the template.
5. Obtain **TestPyPI upload authorization**. On approved main, run the manual workflow
   with `target=testpypi`, the exact 40-character main SHA, the successful matching
   offline acceptance run ID and confirmation
   `PUBLISH postmortem-copilot 0.9.0b1 TO testpypi`. Before approving the protected
   job, inspect its two distributions, metadata, safety report and SHA256SUMS.
6. Verify TestPyPI download/install using [the external demonstration](sdk/beta-demo.md).
   Download only this package from TestPyPI with `--no-deps`, then install the local
   wheel and dependencies from ordinary PyPI. Do not add a secondary package index.
   Inspect version, citations, completion/review status and bundle verification.
7. Obtain **separate production upload authorization**. Recheck name ownership,
   version, main CI, notices and exact artifacts. Dispatch with `target=pypi` and
   confirmation `PUBLISH postmortem-copilot 0.9.0b1 TO pypi`; approve its protected
   environment after reviewing that dispatch's hashes. A fresh build is reviewed
   separately; do not assume its bytes equal the earlier TestPyPI build.
8. Only after an authorized successful upload verify public metadata, provenance
   and installation in a fresh environment. Record exact artifact hashes. Any tag,
   GitHub release announcement, public communication or deployment needs its own
   approval. Existing files are never silently skipped on upload.

Official references: [PyPI pending publishers](https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/),
[PyPA publication with OIDC](https://docs.pypi.org/trusted-publishers/using-a-publisher/),
[GitHub environment protections](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments).

## 8. External developer demonstration

Use [the standalone beta demonstration](sdk/beta-demo.md). The existing Flask or
FastAPI application is copied beside its offline guard into a new application
directory and uses the installed package. It generates finite normal/error/latency
traffic, automatically detects/captures, delivers a simulated report, verifies
claims, closes cleanly and reopens persisted output. The guide includes released
package and prepublication wheel installations, installed CLI inspection and
portable evidence export. The installed acceptance runner exercised both apps.
No internal demo stack, Groq request, API key, paid service or inference experiment
is involved. Complete traffic, causation and correct root-cause identification
are never guaranteed by simulated delivery or successful verification.

## 9. Commits, manual commands and remaining gates

One local integration merge checkpoint incorporates the preserved development
history plus the seven reviewed preparation files. Its exact hash is returned to
the operator and recorded by Git; this document does not attempt a self-referential
commit hash. No push or PR submission is performed automatically.

From this isolated worktree, the operator may push the prepared branch:

```bash
git push -u origin dev/phase10
```

Then open [the main ← dev/phase10 PR](https://github.com/Nochiro/Postmorten/compare/main...dev/phase10?expand=1).
Review the 19 preserved development commits and seven preparation files; attach
the baseline run and this report. Wait for every offline acceptance job on the PR.
Use **Create a merge commit** after explicit approval, rather than squashing or
rebasing away the development history. A suggested PR body is prepared locally at
`.runtime/phase10/pr-body.md`; it can be submitted manually using:

```bash
gh pr create --repo Nochiro/Postmorten --base main --head dev/phase10 \
  --title 'Prepare evidence-backed SDK 0.9.0b1 public beta' \
  --body-file .runtime/phase10/pr-body.md
```

Remaining publication blockers are actual human semantic/bounded-beta approval,
operator review and merge authorization, successful CI for the resulting main SHA,
name/owner confirmation and approved publisher/environment configuration, explicit
workflow activation, and distinct TestPyPI/production upload approvals. No new
critical SDK publication defect was identified in preparation. Technical baseline
acceptance is now green; that is not unconditional human or publication approval.

Stop here. No merge into main, push, tag, namespace registration, publisher setup,
credential creation, TestPyPI/PyPI upload, deployment or additional inference has
been performed. Ordinary pushes and PRs still cannot publish a distribution.
