# High Latency and Elevated 5xx Triage

service: checkout-api
environment: production
severity: sev-2

## Signals
P99 latency exceeds the service SLO, request error rate rises, and dependency timeout errors appear.

## Safe response
Confirm the affected endpoint, compare current deployment with the previous version, inspect APM dependency spans, and throttle traffic only when overload is supported by metrics.
