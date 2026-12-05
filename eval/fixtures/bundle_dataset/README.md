# Curated portable dataset fixture 1.0

`source.json` contains invented request observations: two healthy requests followed
by a typed HTTP 503/RuntimeError. Its draft is explicitly historical fixture text,
not a model input or independently established cause. No private capture, database,
provider response, credential or personal path was copied.

`annotations.json` is separately stored evaluation data. The initiating cause is
unknown; retaining uncertainty is expected. Relevant observations/contradictions
are qualitative fixture annotations, not calibrated diagnostic scores.

`eval.bundle_scenarios.build_dataset(empty_directory)` creates deterministic ZIP
bundles and a real versioned dataset manifest with their checksums, plus separate
annotation files. It includes the gap and missing-request-evidence variants.
Generated binary artifacts are not tracked. The helper uses a fixed export time;
package/format changes can intentionally change checksums without changing labels.
Dataset comparisons never load these annotations into the investigation engine.
