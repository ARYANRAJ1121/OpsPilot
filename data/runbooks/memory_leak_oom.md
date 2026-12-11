# Memory Leak and OOMKilled Pods

service: search-api
environment: production
severity: sev-2

## Signals
Container memory climbs steadily until the kernel OOM killer terminates the process. Pods show OOMKilled as the last termination reason and restart repeatedly. Heap usage grows with traffic and never returns to baseline.

## Safe response
Confirm OOMKilled in pod status and compare memory limits with the previous deployment. A rolling restart buys time but does not fix a leak. Raising memory limits or rolling back requires human approval.
