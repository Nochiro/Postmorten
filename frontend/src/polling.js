// One cancellable status request at a time. Each session owns its timers/controller.
export function createIncidentPoller({
	getStatus, onStatus, onError,
	setTimer = setTimeout, clearTimer = clearTimeout,
	intervalMs = 3000, timeoutMs = 10000,
}) {
	let current = null;

	function clearOwnedTimer(session, key) {
		const handle = session[key];
		session[key] = null;
		clearTimer(handle);
	}

	function end(session) {
		if (current !== session) return;
		current = null;
		clearOwnedTimer(session, "nextTimer");
		clearOwnedTimer(session, "deadline");
		session.controller?.abort();
	}

	function stop() {
		if (current) end(current);
	}

	async function poll(session) {
		if (current !== session) return;
		session.nextTimer = null;
		const controller = new AbortController();
		session.controller = controller;
		let timedOut = false;
		const timeoutError = new Error(`Status request timed out after ${timeoutMs / 1000} seconds`);
		const deadline = new Promise((_, reject) => {
			session.deadline = setTimer(() => {
				if (current !== session) return;
				session.deadline = null;
				timedOut = true;
				controller.abort();
				reject(timeoutError);
			}, timeoutMs);
		});
		try {
			const status = await Promise.race([getStatus(session.id, { signal: controller.signal }), deadline]);
			if (current !== session) return;
			onStatus(status, session.id);
			if (status.status === "complete" || status.status === "failed") end(session);
		} catch (error) {
			if (current !== session) return;
			end(session);
			onError(timedOut ? timeoutError : error, session.id);
		} finally {
			clearOwnedTimer(session, "deadline");
			if (current === session) {
				session.controller = null;
				session.nextTimer = setTimer(() => poll(session), intervalMs);
			}
		}
	}

	function start(id) {
		stop();
		const session = { id, controller: null, nextTimer: null, deadline: null };
		current = session;
		void poll(session);
	}

	return { start, stop };
}
