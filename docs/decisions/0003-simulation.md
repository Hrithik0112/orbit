# ADR 0003: Simulation is the only execution mode

Status: accepted.

Simulation defaults on; this build rejects disabling it. SMTP configuration accepts only the local Mailpit service or loopback. Ads and CRM will be fake adapters. All amounts and synthetic outcomes must remain labeled. Future production connectors require a separate explicit design. Public landing endpoints, contact consent, action policies and destination allowlists arrive with their owning phases; simulation alone does not implement those controls.

Phase 0 only defines health checks and a worker ping task. No campaign action exists yet.
