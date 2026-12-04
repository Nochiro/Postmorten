import { useState } from "react";

export default function ChatPanel({ reviewStatus }) {
	const [localChoice, setLocalChoice] = useState(null);

	return (
		<div className="rounded-lg border border-line bg-surface p-4">
			<div className="mb-3 flex items-center justify-between">
				<h3 className="font-mono text-xs uppercase tracking-wider text-muted">Review</h3>
				<span
					className={`rounded px-1.5 py-0.5 font-mono text-[10px] uppercase ${
						reviewStatus === "approved" ? "text-ok" : "text-warn"
					}`}
				>
					{reviewStatus}
				</span>
			</div>
			<p className="mb-3 text-xs text-muted">
				Human review isn't wired to the backend yet — this is a placeholder UI.
			</p>
			<div className="flex gap-2">
				<button
					onClick={() => setLocalChoice("approved")}
					className={`rounded border px-3 py-1.5 text-xs ${
						localChoice === "approved" ? "border-ok text-ok" : "border-line text-muted"
					}`}
				>
					Approve
				</button>
				<button
					onClick={() => setLocalChoice("revise")}
					className={`rounded border px-3 py-1.5 text-xs ${
						localChoice === "revise" ? "border-warn text-warn" : "border-line text-muted"
					}`}
				>
					Request changes
				</button>
			</div>
		</div>
	);
}