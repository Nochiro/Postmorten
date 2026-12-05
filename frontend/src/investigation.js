// Browser checks mirror the backend contract; the server remains authoritative.
export const KNOWN_SERVICES = ["cart-svc", "frontend-svc", "checkout-svc"];
export const MAX_WINDOW_MS = 900 * 1000;
export const CLOCK_SKEW_MS = 60 * 1000;
// HTML pattern uses v-mode. Reuse this escaped pattern for JavaScript validation.
export const INCIDENT_ID_PATTERN = String.raw`[A-Za-z0-9][A-Za-z0-9_.\-]*`;
const INCIDENT_ID = new RegExp(INCIDENT_ID_PATTERN, "v");
const TIMESTAMP = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,6}))?(Z|([+-])(\d{2}):(\d{2}))$/;

export function isValidIncidentId(value) {
	if (typeof value !== "string" || !value.length || value.length > 128) return false;
	const match = INCIDENT_ID.exec(value);
	return match?.index === 0 && match[0] === value;
}

function epochMilliseconds(year, month, day, hour = 0, minute = 0, second = 0) {
	const date = new Date(0);
	// setUTCFullYear avoids Date.UTC's special interpretation of years 00–99.
	date.setUTCFullYear(year, month - 1, day);
	date.setUTCHours(hour, minute, second, 0);
	return date.getTime();
}

const MIN_TIMESTAMP_US = BigInt(epochMilliseconds(1, 1, 1)) * 1000n;
const MAX_TIMESTAMP_US = BigInt(epochMilliseconds(9999, 12, 31, 23, 59, 59)) * 1000n + 999999n;

export function parseTimestampMicroseconds(value) {
	const match = typeof value === "string" ? TIMESTAMP.exec(value) : null;
	if (!match || match[0] !== value) throw new Error("Use RFC3339 timestamps with seconds and an explicit timezone.");
	const [, y, m, d, hh, mm, ss, fraction = "", zone, sign, oh = "0", om = "0"] = match;
	const [year, month, day, hour, minute, second, offsetHour, offsetMinute] = [y, m, d, hh, mm, ss, oh, om].map(Number);
	const leap = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0);
	const days = [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
	if (year < 1 || month < 1 || month > 12 || day < 1 || day > days[month - 1] ||
		hour > 23 || minute > 59 || second > 59 || offsetHour > 23 || offsetMinute > 59) {
		throw new Error("Invalid calendar date, time or timezone offset.");
	}
	const offset = zone === "Z" ? 0 : (offsetHour * 60 + offsetMinute) * (sign === "+" ? 1 : -1);
	const valueUs = BigInt(epochMilliseconds(year, month, day, hour, minute, second)) * 1000n +
		BigInt(fraction.padEnd(6, "0")) - BigInt(offset) * 60000000n;
	if (valueUs < MIN_TIMESTAMP_US || valueUs > MAX_TIMESTAMP_US) throw new Error("UTC timestamp is outside years 0001–9999.");
	return valueUs;
}

export function defaultTimes(now = Date.now()) {
	const end = new Date(now);
	end.setUTCMilliseconds(0);
	return { start: new Date(end.getTime() - MAX_WINDOW_MS).toISOString(), end: end.toISOString() };
}

export function prepareInvestigation(form, latest = false, now = Date.now()) {
	if (!isValidIncidentId(form.incident_id)) {
		throw new Error("Incident ID must be 1–128 ASCII letters, digits, dots, underscores or hyphens, starting with a letter or digit.");
	}
	const rawReason = form.trigger_reason;
	if (typeof rawReason !== "string" || [...rawReason].length > 2000 ||
		[...rawReason].some((char) => char.charCodeAt(0) < 32 && !"\n\r\t".includes(char))) {
		throw new Error("Enter a reported symptom of at most 2000 characters without disallowed control characters.");
	}
	const reason = rawReason.trim();
	if (!reason) throw new Error("Enter a reported symptom of at most 2000 characters.");
	if (!Array.isArray(form.affected_services) || !form.affected_services.length ||
		form.affected_services.some((service) => !KNOWN_SERVICES.includes(service)) ||
		new Set(form.affected_services).size !== form.affected_services.length) {
		throw new Error("Select one or more supported services without duplicates.");
	}
	const times = latest ? defaultTimes(now) : { start: form.start_time, end: form.end_time };
	const start = parseTimestampMicroseconds(times.start), end = parseTimestampMicroseconds(times.end);
	if (end <= start || end - start > BigInt(MAX_WINDOW_MS) * 1000n) {
		throw new Error("Choose a positive investigation window of at most 15 minutes.");
	}
	if (end > BigInt(Math.trunc(now)) * 1000n + BigInt(CLOCK_SKEW_MS) * 1000n) {
		throw new Error("End time exceeds the 60-second clock-skew allowance.");
	}
	return { ...form, trigger_reason: reason, start_time: times.start, end_time: times.end };
}

export function validationMessage(body, status) {
	if (Array.isArray(body.detail)) {
		return body.detail.map((item) => {
			const location = (item.loc || []).filter((part) => part !== "body").join(".");
			return `${location || "request"}: ${item.msg || "Invalid value"}`;
		}).join("; ") || `Request failed: ${status}`;
	}
	return typeof body.detail === "string" ? body.detail : `Request failed: ${status}`;
}
