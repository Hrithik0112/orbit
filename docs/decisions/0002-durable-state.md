# ADR 0002: PostgreSQL owns runtime state

Status: accepted; implementation begins in Phase 1 (entities) and Phase 4 (runtime).

PostgreSQL will own immutable versions, approvals, runs, leases, timers, attempts and a transactional outbox. Redis/Celery carries notifications and can publish duplicates. Consumers must claim persisted work and use stable action keys. SMTP ambiguous outcomes require reconciliation, not automatic resend. No in-memory timer is authoritative.
