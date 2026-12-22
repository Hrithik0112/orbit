# ADR 0001: Deterministic campaign execution

Status: accepted for MVP.

Use one shared Python package with thin FastAPI and Celery entry points. The model proposes typed content; it never owns control flow or directly dispatches campaign actions. A custom bounded state machine will implement the fixed templates in Phase 4. Framework autonomy is unnecessary for this scope.
