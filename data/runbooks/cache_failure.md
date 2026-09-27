# Cache Failure and Stale Data Recovery

service: checkout-api
environment: production
severity: sev-2

## Signals
Cache miss spikes, stale sessions, elevated backend load, and a cache client timeout.

## Safe response
Validate cache health and TTL configuration. A scoped cache flush is reversible, but do not flush shared cache clusters without evidence of impact.
