# Kubernetes CrashLoopBackOff Recovery

service: api-service
environment: production
severity: sev-1

## Signals
Repeated container restarts, elevated 5xx rate, and a pod in CrashLoopBackOff after a rollout.

## Safe response
1. Check the deployment image and recent configuration change.
2. Inspect logs for startup, connection-pool, and secret errors.
3. Restart only the crashed pod when restart count is below ten.
4. Escalate when repeated restart does not restore ready replicas.

## Guardrail
Do not roll back or delete workloads based on the alert text alone. Cite deployment status and pod evidence.
