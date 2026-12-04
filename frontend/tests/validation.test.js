import test from "node:test";
import assert from "node:assert/strict";
import { INCIDENT_ID_PATTERN, isValidIncidentId, parseTimestampMicroseconds, prepareInvestigation } from "../src/investigation.js";
import { getIncident } from "../src/api/client.js";

const now = Date.parse("2026-11-15T00:00:00Z");
const form = { incident_id: "synthetic_01.demo-id", trigger_reason: "Cart failures", affected_services: ["cart-svc"],
	start_time: "2026-11-14T23:45:00Z", end_time: "2026-11-15T00:00:00Z" };
const prepare = (changes) => prepareInvestigation({ ...form, ...changes }, false, now);

test("HTML v-mode pattern and JavaScript accept valid identifier punctuation", () => {
	const nativeEquivalent = new RegExp(`^(?:${INCIDENT_ID_PATTERN})$`, "v");
	for (const id of ["one", "demo-with-hyphens", "under_score", "one.two", "auto-0123456789abcdef", "x".repeat(128)]) {
		assert.equal(nativeEquivalent.exec(id)?.[0], id);
		assert.equal(isValidIncidentId(id), true);
		assert.equal(prepare({ incident_id: id }).incident_id, id);
	}
});

test("identifier validation rejects spaces slashes Unicode and punctuation", () => {
	const nativeEquivalent = new RegExp(`^(?:${INCIDENT_ID_PATTERN})$`, "v");
	for (const id of ["", "a b", "a/b", "💥", "café", "a?", "a#", "a+", "a:b", "[a]", "a\\b", ".hidden", "-bad", "a\n", "x".repeat(129)]) {
		assert.equal(isValidIncidentId(id), false, id);
		assert.throws(() => prepare({ incident_id: id }));
		if (id.length <= 128) assert.notEqual(nativeEquivalent.exec(id)?.[0], id);
	}
});

test("valid Gregorian leap years and ordinary month lengths", () => {
	for (const date of ["2000-02-29", "2024-02-29", "2026-04-30", "0001-01-01", "0099-12-31"]) {
		assert.equal(typeof parseTimestampMicroseconds(`${date}T00:00:00Z`), "bigint");
	}
});

test("invalid calendar dates are rejected instead of normalized by Date.parse", () => {
	for (const date of ["1900-02-29", "2100-02-29", "2025-02-29", "2026-02-30", "2026-04-31", "2026-00-10", "2026-13-01", "2026-01-00", "0000-01-01"]) {
		assert.throws(() => parseTimestampMicroseconds(`${date}T00:00:00Z`), undefined, date);
	}
});

test("invalid time fields offsets formats and extra precision are rejected", () => {
	for (const time of ["2026-11-14T24:00:00Z", "2026-11-14T00:60:00Z", "2026-11-14T00:00:60Z", "2026-11-14T00:00:00+24:00", "2026-11-14T00:00:00+01:60", "2026-11-14T00:00:00.1234567Z", "2026-11-14T00:00:00Z\n", "2026-11-14 00:00:00Z", "2026-11-14T00:00:00"]) {
		assert.throws(() => parseTimestampMicroseconds(time), undefined, time);
	}
});

test("offset-equivalent times are compared at microsecond precision", () => {
	assert.equal(parseTimestampMicroseconds("2026-11-15T05:30:00.123456+05:30"), parseTimestampMicroseconds("2026-11-14T19:00:00.123456-05:00"));
	assert.throws(() => prepare({ start_time: "2026-11-15T05:30:00+05:30" }));
	assert.throws(() => prepare({ start_time: "2026-11-15T00:00:00.000001Z" }));
});

test("positive one-microsecond and sub-millisecond historical windows pass", () => {
	for (const fraction of ["000001", "000010", "000999"]) {
		const input = { start_time: "2026-11-14T23:59:59.000000Z", end_time: `2026-11-14T23:59:59.${fraction}Z` };
		assert.equal(prepare(input).end_time, input.end_time);
	}
});

test("900 seconds is inclusive and one microsecond beyond is rejected", () => {
	prepare({ start_time: "2026-11-14T23:45:00.123456Z", end_time: "2026-11-15T00:00:00.123456Z" });
	prepare({ start_time: "2026-11-14T23:45:00.123457Z", end_time: "2026-11-15T00:00:00.123456Z" });
	assert.throws(() => prepare({ start_time: "2026-11-14T23:45:00.123455Z", end_time: "2026-11-15T00:00:00.123456Z" }));
});

test("future skew allows exactly 60 seconds but not one extra microsecond", () => {
	prepare({ start_time: "2026-11-15T00:00:00Z", end_time: "2026-11-15T00:01:00Z" });
	assert.throws(() => prepare({ start_time: "2026-11-15T00:00:00Z", end_time: "2026-11-15T00:01:00.000001Z" }));
});

test("pre-epoch fractions and UTC calendar bounds remain exact", () => {
	assert.equal(parseTimestampMicroseconds("1969-12-31T23:59:59.999999Z"), -1n);
	assert.equal(parseTimestampMicroseconds("0001-01-01T00:00:00Z"), -62135596800000000n);
	assert.throws(() => parseTimestampMicroseconds("0001-01-01T00:00:00+00:01"));
	assert.throws(() => parseTimestampMicroseconds("9999-12-31T23:59:59-00:01"));
});

test("raw disallowed reason controls cannot disappear during trimming", () => {
	for (const char of ["\x00", "\x0b", "\x0c", "\x1c", "\x1f"]) {
		assert.throws(() => prepare({ trigger_reason: `${char}symptom` }));
		assert.throws(() => prepare({ trigger_reason: `symptom${char}` }));
	}
	assert.equal(prepare({ trigger_reason: " \t symptom\nsecond line\r " }).trigger_reason, "symptom\nsecond line");
});

test("getIncident forwards AbortSignal without changing status URL behavior", async () => {
	const original = globalThis.fetch, controller = new AbortController();
	try {
		globalThis.fetch = async (url, options) => {
			assert.equal(options.signal, controller.signal);
			assert.ok(url.endsWith("/demo-id_01.test"));
			return { ok: true, json: async () => ({ status: "complete" }) };
		};
		assert.equal((await getIncident("demo-id_01.test", { signal: controller.signal })).status, "complete");
	} finally { globalThis.fetch = original; }
});
