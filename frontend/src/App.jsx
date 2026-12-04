import { useEffect, useRef, useState } from "react";
import { createIncident, getIncident } from "./api/client";
import IncidentTimeline from "./components/IncidentTimeline";
import ChatPanel from "./components/ChatPanel";
import ExportButton from "./components/ExportButton";

import { KNOWN_SERVICES, INCIDENT_ID_PATTERN, defaultTimes, prepareInvestigation } from "./investigation";

import { createIncidentPoller } from "./polling";

export default function App() {
	const [form, setForm] = useState(() => {
		const { start, end } = defaultTimes();
		return {
			incident_id: `incident-${Date.now()}`,
			trigger_reason: "",
			affected_services: ["cart-svc"],
			start_time: start,
			end_time: end,
		};
	});
	const [incident, setIncident] = useState(null);
	const [error, setError] = useState(null);
	const [submitting, setSubmitting] = useState(false);
	const [latestWindow, setLatestWindow] = useState(true);
	const pollerRef = useRef(null);
	const submissionRef = useRef(null);

	useEffect(() => {
		const poller = createIncidentPoller({
			getStatus: getIncident,
			onStatus: (data) => setIncident(data),
			onError: (err, id) => {
				setError(`Status check failed for ${id}: ${err.message}. The investigation may still be running.`);
				setIncident({ status: "unknown", result: null });
			},
		});
		pollerRef.current = poller;
		return () => {
			poller.stop();
			if (pollerRef.current === poller) {
				pollerRef.current = null;
				submissionRef.current = null;
			}
		};
	}, []);

	function toggleService(svc) {
		setForm((f) => ({
			...f,
			affected_services: f.affected_services.includes(svc)
				? f.affected_services.filter((s) => s !== svc)
				: [...f.affected_services, svc],
		}));
	}

	async function handleSubmit(e) {
		e.preventDefault();
		const poller = pollerRef.current;
		if (!poller || submissionRef.current || incident?.status === "running") return;
		const attempt = {};
		submissionRef.current = attempt;
		const isCurrent = () => submissionRef.current === attempt && pollerRef.current === poller;
		poller.stop();
		setError(null);
		setIncident(null);
		setSubmitting(true);
		try {
			const payload = prepareInvestigation(form, latestWindow);
			setForm(payload);
			const accepted = await createIncident(payload);
			if (!isCurrent()) return;
			setIncident({ status: "running", result: null });
			poller.start(accepted.incident_id);
		} catch (err) {
			if (isCurrent()) {
				setIncident(null);
				setError(err.message);
			}
		} finally {
			if (isCurrent()) {
				submissionRef.current = null;
				setSubmitting(false);
			}
		}
	}

	const result = incident?.result;

	return (
		<div className="min-h-screen bg-base">
			<header className="border-b border-line px-6 py-4">
				<h1 className="font-mono text-sm uppercase tracking-widest text-muted">Postmortem Copilot</h1>
			</header>

			<main className="mx-auto max-w-5xl px-6 py-8">
				<form onSubmit={handleSubmit} className="mb-8 space-y-4 rounded-lg border border-line bg-surface p-5">
					<div>
						<label className="mb-1 block text-xs text-muted">Incident ID</label>
						<input
							required
							maxLength={128}
							pattern={INCIDENT_ID_PATTERN}
							value={form.incident_id}
							onChange={(e) => setForm((f) => ({ ...f, incident_id: e.target.value }))}
							className="w-full rounded border border-line bg-surface2 px-3 py-2 font-mono text-sm text-ink outline-none focus:border-accent"
						/>
					</div>
					<div>
						<label className="mb-1 block text-xs text-muted">
							What was reported (symptom, not diagnosis)
						</label>
						<input
							required
							maxLength={2000}
							value={form.trigger_reason}
							onChange={(e) => setForm((f) => ({ ...f, trigger_reason: e.target.value }))}
							placeholder="e.g. users reporting cart page failing to load"
							className="w-full rounded border border-line bg-surface2 px-3 py-2 text-sm text-ink outline-none focus:border-accent"
						/>
					</div>
					<div>
						<label className="mb-1 block text-xs text-muted">Affected services</label>
						<div className="flex gap-2">
							{KNOWN_SERVICES.map((svc) => (
								<button
									type="button"
									key={svc}
									onClick={() => toggleService(svc)}
									className={`rounded border px-3 py-1.5 font-mono text-xs ${
										form.affected_services.includes(svc)
											? "border-accent text-accent"
											: "border-line text-muted"
									}`}
								>
									{svc}
								</button>
							))}
						</div>
					</div>
					<label className="flex items-center gap-2 text-xs text-muted">
						<input type="checkbox" checked={latestWindow} onChange={(e) => {
							setLatestWindow(e.target.checked);
							if (e.target.checked) {
								const { start, end } = defaultTimes();
								setForm((f) => ({ ...f, start_time: start, end_time: end }));
							}
						}} />
						Use the latest 15 minutes at submission (uncheck for historical times)
					</label>
					<div className="grid grid-cols-2 gap-4">
						<div>
							<label className="mb-1 block text-xs text-muted">Start time (UTC)</label>
							<input
								required
								disabled={latestWindow}
								value={form.start_time}
								onChange={(e) => setForm((f) => ({ ...f, start_time: e.target.value }))}
								className="w-full rounded border border-line bg-surface2 px-3 py-2 font-mono text-xs text-ink outline-none focus:border-accent"
							/>
						</div>
						<div>
							<label className="mb-1 block text-xs text-muted">End time (UTC)</label>
							<input
								required
								disabled={latestWindow}
								value={form.end_time}
								onChange={(e) => setForm((f) => ({ ...f, end_time: e.target.value }))}
								className="w-full rounded border border-line bg-surface2 px-3 py-2 font-mono text-xs text-ink outline-none focus:border-accent"
							/>
						</div>
					</div>
					<button
						type="submit"
						disabled={submitting || incident?.status === "running"}
						className="rounded bg-accent px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
					>
						{submitting ? "Submitting…" : incident?.status === "running" ? "Running…" : "Run investigation"}
					</button>
				</form>

				{error && (
					<div className="mb-6 rounded border border-critical bg-surface p-3 text-sm text-critical">
						{error}
					</div>
				)}

				{incident?.status === "running" && (
					<p className="mb-6 font-mono text-xs text-muted">Agent is gathering evidence and reasoning…</p>
				)}

				{incident?.status === "failed" && (
					<div className="mb-6 rounded border border-critical bg-surface p-3 text-sm text-critical">
						Run failed: {result?.error || "unknown error"}
					</div>
				)}

				{result && incident.status === "complete" && (
					<div className="space-y-8">
						<IncidentTimeline
							correlatedFindings={result.correlated_findings}
							hypotheses={result.hypotheses}
						/>

						<div>
							<div className="mb-3 flex items-center justify-between">
								<h3 className="font-mono text-xs uppercase tracking-wider text-muted">Draft postmortem</h3>
								<ExportButton incidentId={result.incident_id} draft={result.draft} />
							</div>
							<pre className="whitespace-pre-wrap rounded-lg border border-line bg-surface p-5 text-sm text-ink">
								{result.draft}
							</pre>
						</div>

						<ChatPanel reviewStatus={result.review_status} />
					</div>
				)}
			</main>
		</div>
	);
}