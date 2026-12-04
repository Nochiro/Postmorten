"""Classify provider failures without exposing keys or retrying exhausted quotas."""
import re


def failure_kind(error):
    status = getattr(error, 'status_code', None)
    message = str(error).lower()
    if status == 413 or 'request too large' in message or 'payload too large' in message:
        return 'oversized_request'
    if status == 429:
        if any(word in message for word in ('per day', 'daily', 'requests per day', 'tokens per day', 'rpd', 'tpd', 'quota')):
            return 'daily_quota'
        return 'temporary_rate_limit'
    return 'provider_failure'


def retry_delay(error):
    if failure_kind(error) != 'temporary_rate_limit':
        return None
    headers = getattr(getattr(error, 'response', None), 'headers', {})
    value = headers.get('retry-after', '')
    try:
        delay = float(value)
    except (TypeError, ValueError):
        match = re.search(r'try again in ([0-9.]+)s', str(error), re.I)
        # Unknown reset time: fail closed rather than a speculative retry.
        if not match:
            return None
        delay = float(match.group(1))
    return max(1, delay + 1) if 0 <= delay <= 59 else None
