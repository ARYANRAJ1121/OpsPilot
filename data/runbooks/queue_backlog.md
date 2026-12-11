# Message Queue Backlog and Consumer Lag

service: orders-worker
environment: production
severity: sev-2

## Signals
Consumer lag grows, the oldest unacked message age rises, and downstream order confirmations are delayed. Workers may be crash-looping or throttled.

## Safe response
Check consumer health and processing errors before scaling. Scaling workers is reversible. Never purge or wipe the queue without human approval: messages would be lost.
