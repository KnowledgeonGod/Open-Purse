# Open Purse progress

## Preserved foundation

- Django app modules, accounts, payment records, Novac test checkout/callback/server verification and fake offline provider.
- PostgreSQL-only local app configuration; pytest uses isolated in-memory SQLite.
- Strict CSP and external static assets.
- Hash-chained ledger and event recorder interface.
- Invite handling, safe upload checks, and existing migrations retained unchanged.

## Shared-purse rework

- **Part A — implemented in workspace, migration awaiting user review/database branch:** private fund pages/list, categories, member cap, equal/custom shares, paid-share voter qualification, organizer-only request filing, roster lock on successful payment, and removal of legacy approval controls from active models/views/templates. New forward migrations prepared; not applied to Neon.
- **Part B — pending:** request voter snapshots, unanimous approvals/rejection, reservation accounting, edit resets, one-open-request and expiry rules.
- **Part C — pending:** waiting period, freeze, idempotent `process_due_payouts`, simulated payout and receipt gate.
- **Part D — pending:** email and in-app notifications and organizer nudges.
- **Part E — pending:** complete event coverage and demo seed with successful demo payments/logins.

## Current verification

- Part A focused suite: 30 passed.
- Full suite and coverage report await completion of the remaining parts.
- `docs/FLOW_SPEC.md` defines the target shared-purse behavior. New database migrations must not run until the Neon database has been branched and the user approves the reviewed files.

## Provider boundaries

Novac hosted checkout and server-side verification run in test mode locally and in the production deployment. Production settings require test mode to keep member payments simulated. The browser never marks payments successful. Payouts remain simulated and must be labeled as such. Never use or expose live keys during local development.
