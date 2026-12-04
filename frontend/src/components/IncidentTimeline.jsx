import EvidenceCard from "./EvidenceCard";

const SEVERITY_DOT = {
	high: "bg-critical",
	medium: "bg-warn",
	low: "bg-info",
};

const CONFIDENCE_WIDTH = {
	high: "w-full",
	medium: "w-2/3",
	low: "w-1/3",
};

const CONFIDENCE_COLOR = {
	high: "bg-critical",
	medium: "bg-warn",
	low: "bg-info",
};

function FindingRow({ finding }) {
	const dot = SEVERITY_DOT[finding.significance] || "bg-muted";
	return (
		<div className="relative pl-8 pb-6">
			<span className={`absolute left-0 top-1 h-3 w-3 rounded-full ${dot} ring-4 ring-base`} />
			<span className="absolute left-[5px] top-4 bottom-[-1.5rem] w-px bg-line" />
			<p className="text-sm text-ink">{finding.description}</p>
			<div className="mt-1 flex flex-wrap gap-1">
				{finding.services_involved?.map((s) => (
					<span key={s} className="rounded border border-line px-1.5 py-0.5 font-mono text-[10px] text-muted">
						{s}
					</span>
				))}
			</div>
			{finding.supporting_evidence?.length > 0 && (
				<div className="mt-2 space-y-1">
					{finding.supporting_evidence.map((ev, i) => (
						<EvidenceCard key={i} text={ev} />
					))}
				</div>
			)}
		</div>
	);
}

function HypothesisCard({ hypothesis }) {
	return (
		<div className="rounded-lg border border-line bg-surface p-4">
			<div className="flex items-start justify-between gap-3">
				<p className="text-sm font-medium text-ink">{hypothesis.root_cause}</p>
				<span className="shrink-0 rounded px-1.5 py-0.5 font-mono text-[10px] uppercase text-muted">
					{hypothesis.confidence}
				</span>
			</div>
			<div className="mt-2 h-1.5 w-full rounded-full bg-surface2">
				<div
					className={`h-1.5 rounded-full ${CONFIDENCE_COLOR[hypothesis.confidence]} ${CONFIDENCE_WIDTH[hypothesis.confidence]}`}
				/>
			</div>
			{hypothesis.contributing_factors?.length > 0 && (
				<ul className="mt-3 space-y-1">
					{hypothesis.contributing_factors.map((f, i) => (
						<li key={i} className="text-xs text-muted">— {f}</li>
					))}
				</ul>
			)}
		</div>
	);
}

export default function IncidentTimeline({ correlatedFindings = [], hypotheses = [] }) {
	return (
		<div className="grid grid-cols-1 gap-8 lg:grid-cols-2">
			<div>
				<h3 className="mb-4 font-mono text-xs uppercase tracking-wider text-muted">Correlated findings</h3>
				{correlatedFindings.length === 0 ? (
					<p className="text-sm text-muted">No findings.</p>
				) : (
					correlatedFindings.map((f, i) => <FindingRow key={i} finding={f} />)
				)}
			</div>
			<div>
				<h3 className="mb-4 font-mono text-xs uppercase tracking-wider text-muted">Hypotheses</h3>
				<div className="space-y-3">
					{hypotheses.length === 0 ? (
						<p className="text-sm text-muted">No hypotheses.</p>
					) : (
						hypotheses.map((h, i) => <HypothesisCard key={i} hypothesis={h} />)
					)}
				</div>
			</div>
		</div>
	);
}