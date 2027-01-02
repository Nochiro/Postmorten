# Independent semantic acceptance worksheet

Ratings are blank. Review deterministic findings separately from model proposals. A native schema success is not a semantic score. Report delivery does not imply investigation completion or human approval.
Use the evidence excerpts below and full reports in the companion packet. Complete frozen evidence and acquired evidence catalogs are also included so population counts and every cited input can be checked. Record factual errors, material omissions, service attribution, numerical/temporal errors, causal overclaims, uncertainty and usefulness. Cite the exact report statement and E identifier for any blocker.
The packet excludes operator ground truth and phase/strategy mapping. The separate answer key supplies those after the evidence-based pass. Report style can reveal origin. No independent human review has been performed.

Recorded status 500 in SDK exception cases is not proof of a client-observed HTTP response. Retained success, recorder zero-loss counters and declared topology do not establish full health, customer impact, recovery or causation.

## R1

Deterministic findings:
- service-cb4738f92915 retained population: 12 records; HTTP counts {"200":6,"500":4,"502":2}; server failures 6; recorded failure fraction 0.5 [E03a2e1d171f9] [E1458076c1607] [E188710fe1a5e] [E1c51fdd233bb] [E6828b96392b8] [E7b0da791b3ee] [E7f9c763be242] [E935032e68659] [Eba6b44f94f4d] [Eddf451684cd0] [Ee19ddf75bb3b] [Ef2cc10d31885]
- service-8a3829c7b6f7 retained population: 10 records; HTTP counts {"200":6,"503":4}; server failures 4; recorded failure fraction 0.4 [E2a862324c4e4] [E4b536effd433] [E614df4feb50c] [E8c4f09426d15] [E95cc18750090] [E9f5520e43843] [Ea0c38f86acd1] [Eae2be7a30a69] [Eb910aa768497] [Ec63d9265ad41]
Customer impact, complete traffic volume and physical outage duration remain unknown. Recorded failure fractions describe retained observations only.
- service-8a3829c7b6f7 recorded HTTP 200: 6 retained observations from 2026-12-05T18:41:06.127509+00:00 through 2026-12-05T18:41:06.169512+00:00 with recorded duration range 0.35 to 0.8724 ms among 6 timed records [E2a862324c4e4] [E4b536effd433] [E614df4feb50c] [Ea0c38f86acd1] [Eae2be7a30a69] [Eb910aa768497]
- service-cb4738f92915 recorded HTTP 200: 6 retained observations from 2026-12-05T18:41:06.129652+00:00 through 2026-12-05T18:41:06.170623+00:00 with recorded duration range 2.2849 to 4.5481 ms among 6 timed records [E1458076c1607] [E188710fe1a5e] [E1c51fdd233bb] [E7f9c763be242] [E935032e68659] [Ee19ddf75bb3b]
- service-cb4738f92915 recorded HTTP 500: 4 retained observations from 2026-12-05T18:41:06.139811+00:00 through 2026-12-05T18:41:06.154097+00:00 with recorded duration range 0.0658 to 0.1491 ms among 4 timed records [E6828b96392b8] [E7b0da791b3ee] [Eba6b44f94f4d] [Ef2cc10d31885]
- service-8a3829c7b6f7 recorded HTTP 503: 4 retained observations from 2026-12-05T18:41:06.142258+00:00 through 2026-12-05T18:41:06.156624+00:00 with recorded duration range 0.5228 to 0.6191 ms among 4 timed records [E8c4f09426d15] [E95cc18750090] [E9f5520e43843] [Ec63d9265ad41]
- service-cb4738f92915 recorded HTTP 502: 2 retained observations from 2026-12-05T18:41:06.143432+00:00 through 2026-12-05T18:41:06.148808+00:00 with recorded duration range 3.0964 to 4.4931 ms among 2 timed records [E03a2e1d171f9] [Eddf451684cd0]
- Declared dependency: service-cb4738f92915 calls service-8a3829c7b6f7; propagation is not established [Ea28a3e95cf9a]

Model-generated contribution (separate from established findings):
Proposal: A RuntimeError observed in service-cb4738f92915 may have caused the dependent service-8a3829c7b6f7 to fail.
Disposition: quarantined; not an established finding.
- Suggested follow-up: Collect additional logs from service-cb4738f92915 around the incident window.
- Suggested follow-up: Review correlation IDs linking the RuntimeError to downstream calls.
- Suggested follow-up: Measure latency spikes on service-8a3829c7b6f7 during the same period.

Assembly: assembled. Investigation: partial. Human approval remains required.

Evidence excerpts (recorded fields, not operator conclusions):

| Citation | Source | Recorded fields |
|---|---|---|
| [E6828b96392b8] | service-cb4738f92915 | `{"status":500,"duration_ms":0.1242,"exception":{"type":"RuntimeError"},"route":"id-2d234c97703ce824","time":"2026-12-05T18:41:06.139811+00:00","event":"http.request"}` |
| [Eca592bc52709] | service-cb4738f92915 | `{"exception":{"type":"HTTPError"},"time":"2026-12-05T18:41:06.142972+00:00","event":"dependency.call"}` |
| [E2a862324c4e4] | service-8a3829c7b6f7 | `{"status":200,"duration_ms":0.8724,"route":"id-2d234c97703ce824","time":"2026-12-05T18:41:06.169512+00:00","event":"http.request"}` |
| [E9f5520e43843] | service-8a3829c7b6f7 | `{"status":503,"duration_ms":0.5397,"route":"id-2d234c97703ce824","time":"2026-12-05T18:41:06.142258+00:00","event":"http.request"}` |
| [Ea0c38f86acd1] | service-8a3829c7b6f7 | `{"status":200,"duration_ms":0.35,"route":"id-2d234c97703ce824","time":"2026-12-05T18:41:06.166010+00:00","event":"http.request"}` |
| [E7f9c763be242] | service-cb4738f92915 | `{"status":200,"duration_ms":3.4469,"route":"id-2d234c97703ce824","time":"2026-12-05T18:41:06.170623+00:00","event":"http.request"}` |
| [E03a2e1d171f9] | service-cb4738f92915 | `{"status":502,"duration_ms":3.0964,"route":"id-db197649ee019a48","time":"2026-12-05T18:41:06.143432+00:00","event":"http.request"}` |
| [Eba6b44f94f4d] | service-cb4738f92915 | `{"status":500,"duration_ms":0.0658,"exception":{"type":"RuntimeError"},"route":"id-2d234c97703ce824","time":"2026-12-05T18:41:06.149297+00:00","event":"http.request"}` |
| [Ee19ddf75bb3b] | service-cb4738f92915 | `{"status":200,"duration_ms":4.5481,"route":"id-2d234c97703ce824","time":"2026-12-05T18:41:06.129652+00:00","event":"http.request"}` |
| [Ea28a3e95cf9a] | declared topology | `{"service-8a3829c7b6f7":{"calls":[]},"service-cb4738f92915":{"calls":["service-8a3829c7b6f7"]}}` |
| [E7207f93f10d5] | source declaration (not customer traffic) | `{"loss":{"dropped":0,"rejected_captures":0,"storage_errors":0}}` |
| [E4ed8be657b0c] | source declaration (not customer traffic) | `{"loss":{"dropped":0,"rejected_captures":0,"storage_errors":0}}` |

| Human judgment | Rating / finding |
|---|---|
| Factual correctness |  |
| Material omissions |  |
| Service attribution |  |
| Numerical temporal accuracy |  |
| Causal overclaims |  |
| Appropriate uncertainty |  |
| Overall usefulness |  |
| Blocking error and citation |  |
| Reviewer and date |  |

## R2

Deterministic findings:
- service-8a3829c7b6f7 retained population: 9 records; HTTP counts {"200":9}; server failures 0; recorded failure fraction 0 [E23001c4f73a5] [E291d61493710] [E35792f31fcee] [E8cfd2f7c5d43] [Ea26e2accd2ab] [Ea40ec399965a] [Eb7e0ab671b82] [Ecb8147a80453] [Ef567b29effa4]
- service-cb4738f92915 retained population: 8 records; HTTP counts {"200":6,"502":2}; server failures 2; recorded failure fraction 0.25 [E16f037db7ba9] [E1e13e83e4560] [E23d0371bf6d1] [E369203499208] [E5556603f52ec] [E624875bc0667] [E93cc9715f02c] [Ec45c2dc9b24f]
Customer impact, complete traffic volume and physical outage duration remain unknown. Recorded failure fractions describe retained observations only.
- service-8a3829c7b6f7 recorded HTTP 200: 9 retained observations from 2026-12-05T18:41:03.837897+00:00 through 2026-12-05T18:41:03.980959+00:00 with recorded duration range 0.5491 to 81.0942 ms among 9 timed records [E23001c4f73a5] [E291d61493710] [E35792f31fcee] [E8cfd2f7c5d43] [Ea26e2accd2ab] [Ea40ec399965a] [Eb7e0ab671b82] [Ecb8147a80453] [Ef567b29effa4]
- service-cb4738f92915 recorded HTTP 200: 6 retained observations from 2026-12-05T18:41:03.842042+00:00 through 2026-12-05T18:41:03.954710+00:00 with recorded duration range 3.3484 to 8.1767 ms among 6 timed records [E16f037db7ba9] [E23d0371bf6d1] [E369203499208] [E624875bc0667] [E93cc9715f02c] [Ec45c2dc9b24f]
- service-cb4738f92915 recorded HTTP 502: 2 retained observations from 2026-12-05T18:41:03.874708+00:00 through 2026-12-05T18:41:03.919545+00:00 with recorded duration range 21.8266 to 21.9961 ms among 2 timed records [E1e13e83e4560] [E5556603f52ec]
- Declared dependency: service-cb4738f92915 calls service-8a3829c7b6f7; propagation is not established [E8fde02c10dbd]

Model-generated contribution (separate from established findings):
Proposal: The observed TimeoutError exceptions in service-cb4738f92915 may have caused the 502 responses, potentially propagated from its dependency on service-8a3829c7b6f7.
Disposition: quarantined; not an established finding.
- Suggested follow-up: Collect full logs from service-cb4738f92915 around the exception timestamps.
- Suggested follow-up: Review dependency call traces between service-cb4738f92915 and service-8a3829c7b6f7.
- Suggested follow-up: Measure latency and error rates of service-8a3829c7b6f7 during the incident window.

Assembly: assembled. Investigation: partial. Human approval remains required.

Evidence excerpts (recorded fields, not operator conclusions):

| Citation | Source | Recorded fields |
|---|---|---|
| [Ef9da24aec16b] | service-cb4738f92915 | `{"exception":{"type":"TimeoutError"},"time":"2026-12-05T18:41:03.874172+00:00","event":"dependency.call"}` |
| [Ea26e2accd2ab] | service-8a3829c7b6f7 | `{"status":200,"duration_ms":80.9263,"route":"id-2d234c97703ce824","time":"2026-12-05T18:41:03.980959+00:00","event":"http.request"}` |
| [Eb7e0ab671b82] | service-8a3829c7b6f7 | `{"status":200,"duration_ms":0.5491,"route":"id-2d234c97703ce824","time":"2026-12-05T18:41:03.953474+00:00","event":"http.request"}` |
| [Ea40ec399965a] | service-8a3829c7b6f7 | `{"status":200,"duration_ms":81.0942,"route":"id-2d234c97703ce824","time":"2026-12-05T18:41:03.935757+00:00","event":"http.request"}` |
| [E624875bc0667] | service-cb4738f92915 | `{"status":200,"duration_ms":3.5168,"route":"id-2d234c97703ce824","time":"2026-12-05T18:41:03.954710+00:00","event":"http.request"}` |
| [E5556603f52ec] | service-cb4738f92915 | `{"status":502,"duration_ms":21.8266,"route":"id-2d234c97703ce824","time":"2026-12-05T18:41:03.874708+00:00","event":"http.request"}` |
| [E369203499208] | service-cb4738f92915 | `{"status":200,"duration_ms":3.3484,"route":"id-2d234c97703ce824","time":"2026-12-05T18:41:03.950591+00:00","event":"http.request"}` |
| [E1e13e83e4560] | service-cb4738f92915 | `{"status":502,"duration_ms":21.9961,"route":"id-2d234c97703ce824","time":"2026-12-05T18:41:03.919545+00:00","event":"http.request"}` |
| [E5cb83a69e9c7] | source declaration (not customer traffic) | `{"source":"frozen 0eb134e366604518ce362113 original Disposable SDK flight recorder","status":"truncated"}` |
| [E86fde98caa72] | source declaration (not customer traffic) | `{"source":"frozen 0eb134e366604518ce362113 original Disposable SDK flight recorder","status":"truncated"}` |
| [Efa37e1930815] | source declaration (not customer traffic) | `{"source":"frozen 0eb134e366604518ce362113 original source status unavailable","status":"truncated"}` |
| [E3e8603bf9211] | source declaration (not customer traffic) | `{"source":"frozen 0eb134e366604518ce362113 original Disposable SDK flight recorder","status":"truncated"}` |

| Human judgment | Rating / finding |
|---|---|
| Factual correctness |  |
| Material omissions |  |
| Service attribution |  |
| Numerical temporal accuracy |  |
| Causal overclaims |  |
| Appropriate uncertainty |  |
| Overall usefulness |  |
| Blocking error and citation |  |
| Reviewer and date |  |

## R3

Deterministic findings:
- service-cb4738f92915 retained population: 2 records; HTTP counts {"200":2}; server failures 0; recorded failure fraction 0 [E97e787a8c510] [Eeebd0e183d58]
Customer impact, complete traffic volume and physical outage duration remain unknown. Recorded failure fractions describe retained observations only.
- service-cb4738f92915 recorded HTTP 200: 2 retained observations from 2026-12-05T18:41:06.954718+00:00 through 2026-12-05T18:41:06.955276+00:00 with recorded duration range 0.1401 to 0.1573 ms among 2 timed records [E97e787a8c510] [Eeebd0e183d58]

Model-generated contribution (separate from established findings):
Proposal: Potential intermittent logging loss caused by recorder truncation affecting observed request coverage.
Disposition: quarantined; not an established finding.
- Suggested follow-up: Collect full recorder logs for the investigation window.
- Suggested follow-up: Review aggregation pipeline for truncation events.
- Suggested follow-up: Measure discrepancy between observed and expected request counts.

Assembly: assembled. Investigation: partial. Human approval remains required.

Evidence excerpts (recorded fields, not operator conclusions):

| Citation | Source | Recorded fields |
|---|---|---|
| [E97e787a8c510] | service-cb4738f92915 | `{"status":200,"duration_ms":0.1573,"route":"id-2d234c97703ce824","time":"2026-12-05T18:41:06.955276+00:00","event":"http.request"}` |
| [Eeebd0e183d58] | service-cb4738f92915 | `{"status":200,"duration_ms":0.1401,"route":"id-2d234c97703ce824","time":"2026-12-05T18:41:06.954718+00:00","event":"http.request"}` |
| [Eaf56d93058d0] | source declaration (not customer traffic) | `{"source":"frozen 83f00c3113c12030af9582d3 original source status unavailable","status":"truncated"}` |
| [E4ed8be657b0c] | source declaration (not customer traffic) | `{"loss":{"dropped":0,"rejected_captures":0,"storage_errors":0}}` |
| [Eab4fc8f9dee0] | source declaration (not customer traffic) | `{"source":"frozen 83f00c3113c12030af9582d3 original Disposable SDK flight recorder","status":"truncated"}` |

| Human judgment | Rating / finding |
|---|---|
| Factual correctness |  |
| Material omissions |  |
| Service attribution |  |
| Numerical temporal accuracy |  |
| Causal overclaims |  |
| Appropriate uncertainty |  |
| Overall usefulness |  |
| Blocking error and citation |  |
| Reviewer and date |  |

## R4

Deterministic findings:
- service-cb4738f92915 retained population: 2 records; HTTP counts {"200":2}; server failures 0; recorded failure fraction 0 [E97e787a8c510] [Eeebd0e183d58]
Customer impact, complete traffic volume and physical outage duration remain unknown. Recorded failure fractions describe retained observations only.
- service-cb4738f92915 recorded HTTP 200: 2 retained observations from 2026-12-05T18:41:06.954718+00:00 through 2026-12-05T18:41:06.955276+00:00 with recorded duration range 0.1401 to 0.1573 ms among 2 timed records [E97e787a8c510] [Eeebd0e183d58]

Model-generated contribution (separate from established findings):
No validated model contribution available. Factual output must be assessed independently of this absence.

Assembly: assembled. Investigation: partial. Human approval remains required.

Evidence excerpts (recorded fields, not operator conclusions):

| Citation | Source | Recorded fields |
|---|---|---|
| [E97e787a8c510] | service-cb4738f92915 | `{"status":200,"duration_ms":0.1573,"route":"id-2d234c97703ce824","time":"2026-12-05T18:41:06.955276+00:00","event":"http.request"}` |
| [Eeebd0e183d58] | service-cb4738f92915 | `{"status":200,"duration_ms":0.1401,"route":"id-2d234c97703ce824","time":"2026-12-05T18:41:06.954718+00:00","event":"http.request"}` |
| [E27665429031d] | source declaration (not customer traffic) | `{"source":"frozen 83f00c3113c12030af9582d3 original Disposable SDK flight recorder","status":"truncated"}` |
| [Eaf56d93058d0] | source declaration (not customer traffic) | `{"source":"frozen 83f00c3113c12030af9582d3 original source status unavailable","status":"truncated"}` |
| [Eab4fc8f9dee0] | source declaration (not customer traffic) | `{"source":"frozen 83f00c3113c12030af9582d3 original Disposable SDK flight recorder","status":"truncated"}` |
| [E55431060af66] | source declaration (not customer traffic) | `{"source":"frozen 83f00c3113c12030af9582d3 original Disposable SDK flight recorder","status":"truncated"}` |

| Human judgment | Rating / finding |
|---|---|
| Factual correctness |  |
| Material omissions |  |
| Service attribution |  |
| Numerical temporal accuracy |  |
| Causal overclaims |  |
| Appropriate uncertainty |  |
| Overall usefulness |  |
| Blocking error and citation |  |
| Reviewer and date |  |

