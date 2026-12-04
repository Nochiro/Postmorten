from datetime import datetime, timedelta, timezone
from tools_metrics import query_metrics

now = datetime.now(timezone.utc)
start = (now - timedelta(minutes=30)).isoformat()
end = now.isoformat()

result = query_metrics(
    service="checkout-svc",
    metric_name="checkout_requests_total",
    start_time=start,
    end_time=end,
)

import json
print(json.dumps(result, indent=2))
