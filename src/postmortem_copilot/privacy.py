"""Bounded, conservative collection. Patterns cannot recognize every secret or PII."""
from dataclasses import dataclass
import math
import re


@dataclass(frozen=True)
class Privacy:
    capture_messages: bool = False
    allowed_fields: tuple[str, ...] = ('operation', 'outcome', 'count', 'component')
    redact_values: tuple[str, ...] = ()
    patterns: tuple[str, ...] = ()
    max_text: int = 1024

    def __post_init__(self):
        if type(self.max_text) is not int or not 32 <= self.max_text <= 4096 or len(self.patterns) > 16 or len(self.redact_values) > 64:
            raise ValueError('invalid privacy bounds')
        if len(self.allowed_fields)>32 or any(not isinstance(key,str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_.-]{0,63}',key) for key in self.allowed_fields):
            raise ValueError('invalid metadata allowlist')
        if any(not isinstance(value,str) or len(value)>4096 for value in (*self.redact_values,*self.patterns)):
            raise ValueError('redaction values/patterns must be bounded strings')
        for pattern in self.patterns:
            re.compile(pattern)

    def text(self, value):
        text = value[:self.max_text] if isinstance(value, str) else ''
        for value in self.redact_values:
            if value:
                text = text.replace(value, '[REDACTED]')
        text = re.sub(r'(?i)(?:bearer\s+\S+|(?:password|token|secret|api[_-]?key|session)\s*[=:]\s*\S+|\b(?:gsk_|sk-)[A-Za-z0-9_-]+)', '[REDACTED]', text)
        for pattern in self.patterns:
            text = re.sub(pattern, '[REDACTED]', text)
        return ''.join(c for c in text if c >= ' ' or c in '\n\t')[:self.max_text]

    def metadata(self, value):
        result = {}
        if not isinstance(value, dict):
            return result
        for key in self.allowed_fields[:32]:
            if re.search(r'(?i)password|token|secret|auth|cookie|key|session', key):
                continue
            item = value.get(key)
            if isinstance(item, str): result[key] = self.text(item)
            elif item is None or isinstance(item, (bool, int)) or isinstance(item, float) and math.isfinite(item):
                if key in value: result[key] = item
        return result
