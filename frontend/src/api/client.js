import { validationMessage } from "../investigation.js";

const API_BASE = "http://localhost:8001";

export async function createIncident(payload) {
	const res = await fetch(`${API_BASE}/incidents`, {
		method: "POST",
		headers: { "Content-Type": "application/json" },
		body: JSON.stringify(payload),
	});
	if (!res.ok) {
		const body = await res.json().catch(() => ({}));
		throw new Error(validationMessage(body, res.status));
	}
	return res.json();
}

export async function getIncident(incidentId, { signal } = {}) {
	const res = await fetch(`${API_BASE}/incidents/${encodeURIComponent(incidentId)}`, { signal });
	if (!res.ok) {
		if (res.status === 404) throw new Error("Incident not found");
		throw new Error(`Request failed: ${res.status}`);
	}
	return res.json();
}