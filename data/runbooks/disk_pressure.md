# Node Disk Pressure and Evictions

service: logging-agent
environment: production
severity: sev-2

## Signals
Nodes report the DiskPressure condition, kubelet evicts pods, and writes fail with "no space left on device". Log volume or image cache fills the root filesystem.

## Safe response
Identify the largest consumers on the node, rotate or truncate oversized logs, and prune unused images. Do not delete persistent volumes. Cordon the node if pressure keeps returning.
