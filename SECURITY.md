# NexoRun security checklist

- Replace sample secrets and database password before running.
- Require HTTPS and configure exact allowed origins.
- Validate Telegram initData on every API request and enforce freshness.
- Keep Docker socket accessible only to trusted API/worker services; never expose it over TCP.
- Workload containers run non-root, with a read-only root filesystem, per-project network, CPU/RAM/PID limits, dropped capabilities and no-new-privileges.
- Project containers share the host kernel. Use separate VMs or a stronger runtime (Kata/Firecracker) for untrusted public multi-tenant execution.
- Configure host firewall and outbound egress controls, including metadata-service blocking.
- Disk use is monitored against project source directory limits; this is not a hard kernel filesystem quota for all container writable layers.
- Add encrypted backups, restore drills, alerting, abuse detection and log retention.
- GitHub OAuth tokens are encrypted at rest; use least-privilege OAuth scopes and rotate/revoke credentials as needed.
- Cryptocurrency payments must be tested in provider sandbox and only credited after verified signed webhook confirmation.
- Review privacy, payments, tax, sanctions and consumer-protection rules for the service jurisdiction.
