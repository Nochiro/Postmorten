import test from "node:test";
import assert from "node:assert/strict";
import { defaultTimes, prepareInvestigation, validationMessage } from "../src/investigation.js";
import { createIncident, getIncident } from "../src/api/client.js";

const now = Date.parse("2026-11-15T00:00:00Z");
const form = { incident_id: "synthetic-browser_01", trigger_reason: "Cart failures", affected_services: ["cart-svc"],
	start_time: "2026-11-14T23:45:00Z", end_time: "2026-11-15T00:00:00Z" };

test("default is a fresh 15-minute window at submission", () => {
	const initial = defaultTimes(now), later = prepareInvestigation(form, true, now + 600000);
	assert.equal(Date.parse(initial.end) - Date.parse(initial.start), 900000);
	assert.equal(later.end_time, "2026-11-15T00:10:00.000Z");
	assert.equal(Date.parse(later.end_time) - Date.parse(later.start_time), 900000);
});

test("historical offsets retain their explicit timezone without truncation", () => {
	const result = prepareInvestigation({ ...form, start_time: "2026-11-15T05:15:00+05:30", end_time: "2026-11-15T05:30:00+05:30" }, false, now);
	assert.equal(result.start_time, "2026-11-15T05:15:00+05:30");
	assert.equal(result.end_time, "2026-11-15T05:30:00+05:30");
});

for (const [label, change] of Object.entries({
	emptyServices: { affected_services: [] }, unknownService: { affected_services: ["unknown"] },
	duplicateServices: { affected_services: ["cart-svc", "cart-svc"] },
	naiveTime: { start_time: "2026-11-14T23:45:00" }, malformedTime: { start_time: "bad" },
	reversed: { start_time: "2026-11-15T00:01:00Z" }, zero: { start_time: form.end_time },
	oversized: { start_time: "2026-11-14T23:44:59Z" },
	future: { start_time: "2026-11-15T00:00:00Z", end_time: "2026-11-15T00:01:01Z" },
	emptyReason: { trigger_reason: "   " }, longReason: { trigger_reason: "x".repeat(2001) },
	invalidId: { incident_id: "bad/id" }, longId: { incident_id: "x".repeat(129) },
})) test(`invalid form: ${label}`, () => assert.throws(() => prepareInvestigation({ ...form, ...change }, false, now)));

test("Pydantic and conflict errors are readable", () => {
	assert.equal(validationMessage({ detail: [{ loc: ["body", "affected_services", 0], msg: "Unsupported service" }] }, 422), "affected_services.0: Unsupported service");
	assert.equal(validationMessage({ detail: "incident_id already exists" }, 409), "incident_id already exists");
	assert.equal(validationMessage({}, 500), "Request failed: 500");
});

test("rejected creation produces a useful error and permits a later submission", async () => {
	const original = globalThis.fetch;
	try {
		globalThis.fetch = async () => ({ ok: false, status: 422, json: async () => ({ detail: [{ loc: ["body", "start_time"], msg: "Invalid timestamp" }] }) });
		await assert.rejects(createIncident(form), /start_time: Invalid timestamp/);
		globalThis.fetch = async () => ({ ok: true, json: async () => ({ incident_id: form.incident_id, status: "running" }) });
		assert.equal((await createIncident(form)).status, "running");
	} finally { globalThis.fetch = original; }
});

test("status identifiers are URL-encoded", async () => {
	const original = globalThis.fetch;
	try {
		globalThis.fetch = async (url) => { assert.ok(url.endsWith("/a%2Fb")); return { ok: true, json: async () => ({ status: "complete" }) }; };
		assert.equal((await getIncident("a/b")).status, "complete");
	} finally { globalThis.fetch = original; }
});

test("historical fractional seconds are submitted unchanged", () => {
	const result = prepareInvestigation({ ...form, start_time: "2026-11-14T23:45:00.123456Z", end_time: "2026-11-15T00:00:00.123456Z" }, false, now + 1000);
	assert.equal(result.start_time, "2026-11-14T23:45:00.123456Z");
	assert.equal(result.end_time, "2026-11-15T00:00:00.123456Z");
});
