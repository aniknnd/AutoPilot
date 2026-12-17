"""Security package.

- secret_store.py (Phase 3, lead workstream): OS-keyring backed API-key storage.
  API keys must never be written to SQLite or the frontend bundle.
- approvals.py (Phase 6): PermissionManager — LOW/MEDIUM/HIGH action levels,
  pending-approval futures, session grants, and an emergency stop that denies
  every pending action until reset. All computer-control / tool execution
  must pass through PermissionManager.check() before acting.
"""
