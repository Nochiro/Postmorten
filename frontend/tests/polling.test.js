import test from "node:test";
import assert from "node:assert/strict";
import { createIncidentPoller } from "../src/polling.js";
import { getIncident } from "../src/api/client.js";

async function flush() {
	for (let index = 0; index < 8; index++) await Promise.resolve();
}

class Timers {
	now = 0;
	serial = 0;
	pending = new Map();
	set = (fn, delay) => {
		const id = ++this.serial;
		this.pending.set(id, { fn, at: this.now + delay });
		return id;
	};
	clear = (id) => this.pending.delete(id);
	async advance(ms) {
		const target = this.now + ms;
		for (;;) {
			const next = [...this.pending].filter(([, entry]) => entry.at <= target).sort((a, b) => a[1].at - b[1].at)[0];
			if (!next) break;
			this.now = next[1].at;
			this.pending.delete(next[0]);
			next[1].fn();
			await flush();
		}
		this.now = target;
		await flush();
	}
}

function setup(overrides = {}) {
	const timers = new Timers(), calls = [], statuses = [], errors = [];
	const poller = createIncidentPoller({
		getStatus: (id, { signal }) => new Promise((resolve, reject) => calls.push({ id, signal, resolve, reject })),
		onStatus: (data, id) => statuses.push({ data, id }),
		onError: (error, id) => errors.push({ error, id }),
		setTimer: timers.set, clearTimer: timers.clear,
		...overrides,
	});
	return { timers, calls, statuses, errors, poller };
}

test("slow requests never overlap and next poll waits until completion plus interval", async () => {
	const { poller, timers, calls } = setup({ timeoutMs: 30000 });
	poller.start("one");
	assert.equal(calls.length, 1);
	await timers.advance(12000);
	assert.equal(calls.length, 1);
	calls[0].resolve({ status: "running" }); await flush();
	await timers.advance(2999); assert.equal(calls.length, 1);
	await timers.advance(1); assert.equal(calls.length, 2);
	poller.stop();
});

for (const terminal of ["complete", "failed"]) test(`${terminal} stops polling and clears timers`, async () => {
	const { poller, timers, calls, statuses } = setup();
	poller.start("one"); calls[0].resolve({ status: terminal }); await flush();
	assert.equal(statuses[0].data.status, terminal);
	assert.equal(timers.pending.size, 0);
	await timers.advance(60000); assert.equal(calls.length, 1);
});

test("cancellation aborts the status request and ignores its later success", async () => {
	const { poller, timers, calls, statuses, errors } = setup();
	poller.start("one"); poller.stop();
	assert.equal(calls[0].signal.aborted, true);
	calls[0].resolve({ status: "complete" }); await flush(); await timers.advance(60000);
	assert.deepEqual(statuses, []); assert.deepEqual(errors, []);
	assert.equal(timers.pending.size, 0); assert.equal(calls.length, 1);
});

test("cancelled request rejection is silent", async () => {
	const { poller, calls, errors } = setup();
	poller.start("one"); poller.stop();
	calls[0].reject(new Error("aborted late")); await flush();
	assert.deepEqual(errors, []);
});

test("stopping during the interval prevents the next request", async () => {
	const { poller, timers, calls } = setup();
	poller.start("one"); calls[0].resolve({ status: "running" }); await flush();
	poller.stop(); await timers.advance(60000);
	assert.equal(calls.length, 1); assert.equal(timers.pending.size, 0);
});

test("old success cannot update or terminate a newer investigation", async () => {
	const { poller, calls, statuses, timers } = setup();
	poller.start("old"); poller.start("new");
	assert.equal(calls[0].signal.aborted, true);
	calls[0].resolve({ status: "complete" }); await flush();
	assert.deepEqual(statuses, []); assert.equal(calls[1].signal.aborted, false);
	calls[1].resolve({ status: "running" }); await flush();
	await timers.advance(3000);
	assert.deepEqual(calls.map((call) => call.id), ["old", "new", "new"]);
	poller.stop();
});

test("old errors cannot clear or report against a newer session", async () => {
	const { poller, calls, errors, timers } = setup();
	poller.start("old"); poller.start("new");
	calls[0].reject(new Error("old network error")); await flush();
	assert.deepEqual(errors, []); assert.equal(calls[1].signal.aborted, false);
	calls[1].resolve({ status: "running" }); await flush(); await timers.advance(3000);
	assert.equal(calls.length, 3); poller.stop();
});

test("a cleared old interval callback cannot control the new session", async () => {
	const { poller, calls, timers } = setup();
	poller.start("old"); calls[0].resolve({ status: "running" }); await flush();
	const stale = [...timers.pending.values()][0].fn;
	poller.start("new"); stale(); await flush();
	assert.equal(calls.length, 2); assert.equal(calls[1].signal.aborted, false);
	poller.stop();
});

test("a queued old deadline cannot abort the new request", async () => {
	const { poller, calls, timers, errors } = setup();
	poller.start("old"); const stale = [...timers.pending.values()][0].fn;
	poller.start("new"); stale(); await flush();
	assert.equal(calls[1].signal.aborted, false); assert.deepEqual(errors, []);
	poller.stop();
});

test("terminal callback starting a new session is not cleared by old cleanup", async () => {
	let poller;
	const state = setup({ onStatus: () => poller.start("new") }); poller = state.poller;
	poller.start("old"); state.calls[0].resolve({ status: "complete" }); await flush();
	assert.equal(state.calls.length, 2); assert.equal(state.calls[1].signal.aborted, false);
	assert.equal(state.timers.pending.size, 1); poller.stop();
});

test("polling error is reported once without retrying or resubmitting", async () => {
	const { poller, calls, timers, errors } = setup();
	poller.start("one"); calls[0].reject(new Error("Request failed: 503")); await flush();
	assert.equal(errors.length, 1); assert.match(errors[0].error.message, /503/);
	assert.equal(errors[0].id, "one"); await timers.advance(60000);
	assert.equal(calls.length, 1); assert.equal(timers.pending.size, 0);
});

test("error callback can start a new session without stale timer cleanup", async () => {
	let poller;
	const state = setup({ onError: () => poller.start("new") }); poller = state.poller;
	poller.start("old"); state.calls[0].reject(new Error("old error")); await flush();
	assert.equal(state.calls[1].signal.aborted, false); assert.equal(state.timers.pending.size, 1);
	poller.stop();
});

test("timeout aborts even a fetch that ignores cancellation and bounds the session", async () => {
	const { poller, calls, timers, errors, statuses } = setup();
	poller.start("one"); await timers.advance(10000);
	assert.equal(calls[0].signal.aborted, true); assert.equal(errors.length, 1);
	assert.match(errors[0].error.message, /timed out after 10 seconds/);
	calls[0].resolve({ status: "complete" }); await flush(); await timers.advance(60000);
	assert.deepEqual(statuses, []); assert.equal(calls.length, 1); assert.equal(timers.pending.size, 0);
});

test("abort-aware fetch rejection still reports the readable timeout", async () => {
	const { poller, calls, timers, errors } = setup();
	poller.start("one");
	calls[0].signal.addEventListener("abort", () => calls[0].reject(new DOMException("Aborted", "AbortError")), { once: true });
	await timers.advance(10000);
	assert.equal(errors.length, 1); assert.match(errors[0].error.message, /timed out/);
});

test("API polling waits for the complete JSON body and forwards cancellation", async () => {
	const original = globalThis.fetch, timers = new Timers(), calls = [], statuses = [];
	let releaseBody;
	const body = new Promise((resolve) => { releaseBody = resolve; });
	const poller = createIncidentPoller({
		getStatus: getIncident, onStatus: (data) => statuses.push(data),
		onError: (error) => assert.fail(error.message),
		setTimer: timers.set, clearTimer: timers.clear, timeoutMs: 30000,
	});
	try {
		globalThis.fetch = async (url, { signal }) => {
			calls.push({ url, signal });
			return { ok: true, json: async () => calls.length === 1 ? body : { status: "complete" } };
		};
		poller.start("demo-id"); await flush();
		await timers.advance(12000);
		assert.equal(calls.length, 1); assert.deepEqual(statuses, []);
		assert.ok(calls[0].signal instanceof AbortSignal);
		releaseBody({ status: "running" }); await flush();
		await timers.advance(3000);
		assert.equal(calls.length, 2);
		assert.deepEqual(statuses.map((data) => data.status), ["running", "complete"]);
		assert.equal(timers.pending.size, 0);
	} finally { poller.stop(); globalThis.fetch = original; }
});

test("old cleanup cannot clear a new deadline when timer handles are recycled", async () => {
	const pending = new Map(), free = [];
	let serial = 0, poller;
	const state = setup({
		setTimer: (fn) => {
			const handle = free.pop() ?? ++serial;
			pending.set(handle, fn);
			return handle;
		},
		clearTimer: (handle) => { if (pending.delete(handle)) free.push(handle); },
		onStatus: () => poller.start("new"),
	});
	poller = state.poller;
	poller.start("old"); state.calls[0].resolve({ status: "complete" }); await flush();
	assert.equal(state.calls[1].signal.aborted, false);
	assert.equal(pending.size, 1);
	assert.equal([...pending.keys()][0], 1);
	poller.stop();
});
