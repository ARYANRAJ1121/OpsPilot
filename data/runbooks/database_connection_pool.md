# Database Connection Pool Exhaustion

service: payments-api
environment: production
severity: sev-1

## Signals
Connection timeout logs, database pool saturation, a recent deployment changing pool size, and 503 responses.

## Safe response
Verify pool utilization and deployment diff. Restart only unhealthy application pods. Rollback requires human approval because it changes the deployed version.
