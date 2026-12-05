# Verification corpus 1.0

All observations are synthetic. No production/private capture, credential or
provider response was copied. `eval/verification_corpus.py` constructs three
requests: 200/10ms at t+1, 500/30ms with ValueError at t+2, and 200/20ms at t+3.
The response/exception and runtime timestamps share an explicitly declared test
clock. Metrics, lineage and window definitions are declared test inputs.

`corpus.json` fixes 62 parent cases and 64 atomic expected verdicts from these
facts, elementary arithmetic and conservative evidence requirements. It contains
63 material atoms plus one nonfactual recommendation. Two additional envelope cases
independently score inventory omissions and claim-limit handling, outside the
per-atom confusion matrix. Expected labels are not
computed from verifier output. They remained unchanged during implementation.

The development split has 56 atoms; the surface-form held-out split has eight.
The latter was authored in this phase, not collected from an independent external
benchmark. Unsupported paraphrases are reported as misses; no grammar was added
to make the held-out wording pass. Test variant names and expected verdicts stay
in the evaluator and never enter model/verifier state.

Verdict confusion is scored on each independent oracle atom so extraction failures
cannot silently change its denominator. Whole-report extraction is independently
scored by matching normalized atom text against parent-report extraction. Material
coverage excludes the nonfactual recommendation; all-atom coverage includes it.
Grammar-unrecognized rate uses the grammar rule, not every NOT_CHECKABLE verdict.
Per-category/split outcomes, false supports, false contradictions, abstentions,
parent false-support cases and single-process timings are all reported.

A hash only checks content consistency. Synthetic source lineage is an explicit
fixture declaration, not evidence of real monitoring-source authenticity.
