import { useEffect, useRef, useState } from "react";
import { createIncident, getIncident } from "./api/client";
import IncidentTimeline from "./components/IncidentTimeline";
import ChatPanel from "./components/ChatPanel";
import ExportButton from "./components/ExportButton";

const KNOWN_SERVICES = ["cart-svc", "frontend-svc", "checkout-svc"];

function defaultTimes() {
	const end = new Date();
	const start = new Date(end.getTime() - 30 * 60 * 1000);
	const iso = (d) => d.toISOString().replace(/\.\d+Z$/, "Z");
	return { start: iso(start), end: iso(end) };
}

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
	const pollRef = useRef(null);

	useEffect(() => () => clearInterval(pollRef.current), []);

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
		setError(null);
		setIncident(null);
		try {
			await createIncident(form);
			setIncident({ status: "running", result: null });
			pollRef.current = setInterval(async () => {
				try {
					const data = await getIncident(form.incident_id);
					setIncident(data);
					if (data.status === "complete" || data.status === "failed") {
						clearInterval(pollRef.current);
					}
				} catch (err) {
					setError(err.message);
					clearInterval(pollRef.current);
				}
			}, 3000);
		} catch (err) {
			setError(err.message);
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
					<div className="grid grid-cols-2 gap-4">
						<div>
							<label className="mb-1 block text-xs text-muted">Start time (UTC)</label>
							<input
								value={form.start_time}
								onChange={(e) => setForm((f) => ({ ...f, start_time: e.target.value }))}
								className="w-full rounded border border-line bg-surface2 px-3 py-2 font-mono text-xs text-ink outline-none focus:border-accent"
							/>
						</div>
						<div>
							<label className="mb-1 block text-xs text-muted">End time (UTC)</label>
							<input
								value={form.end_time}
								onChange={(e) => setForm((f) => ({ ...f, end_time: e.target.value }))}
								className="w-full rounded border border-line bg-surface2 px-3 py-2 font-mono text-xs text-ink outline-none focus:border-accent"
							/>
						</div>
					</div>
					<button
						type="submit"
						disabled={incident?.status === "running"}
						className="rounded bg-accent px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
					>
						{incident?.status === "running" ? "Running…" : "Run investigation"}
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