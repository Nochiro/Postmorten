export default function ExportButton({ incidentId, draft }) {
	function handleExport() {
		const blob = new Blob([draft], { type: "text/markdown" });
		const url = URL.createObjectURL(blob);
		const a = document.createElement("a");
		a.href = url;
		a.download = `${incidentId}-postmortem.md`;
		a.click();
		URL.revokeObjectURL(url);
	}

	return (
		<button
			onClick={handleExport}
			className="rounded border border-line bg-surface2 px-3 py-1.5 text-xs text-ink hover:border-accent hover:text-accent"
		>
			Export .md
		</button>
	);
}