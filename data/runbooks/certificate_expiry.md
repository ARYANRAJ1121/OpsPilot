# TLS Certificate Expiry

service: edge-gateway
environment: production
severity: sev-1

## Signals
Clients fail the TLS handshake with "certificate has expired" or x509 errors. Error rate jumps at a fixed time rather than after a deployment.

## Safe response
Check the certificate notAfter date and the renewal job (for example cert-manager). Renew and reload the gateway. Rotating secrets is high-risk and needs human approval.
