# Open Purse architecture

## Dependency direction

```text
accounts ---> core
funds ------> accounts, core
payments ---> funds, core
approvals --> payments, funds, core
ledger -----> funds, core

domain services ---> core EventRecorder contract <--- LedgerEventRecorder
funds views -------> core ledger status port <------- Ledger verifier
```

The ledger remains an append-only hash chain behind the shared event interface. Payments remain server-verified through Novac; spending payouts are separately simulated until test-mode payout support is confirmed.

## Product flow

An organizer creates a private room/block purse, chooses a target and roommate cap (excluding the organizer), then invites roommates. The target is divided into equal member shares; any leftover kobo is assigned one-by-one in `joined_at`, then membership ID order. Before the first roommate successfully pays, the organizer may set a custom whole-kobo share; all remaining shares are recalculated across non-custom members. The organizer's payment does not lock the roster; the first roommate payment does.

A member is eligible to vote only when successful payments to that fund total at least their assigned share. The organizer may file a withdrawal but cannot vote on it. Every other eligible member must approve; any rejection rejects the request. Approval records a waiting period, during which any request voter may freeze approval. Funds, request processing, reservations, notifications, receipts and ledger entries are handled by the owning app service and event recorder.

## Request path

1. `config.urls` routes to an app view.
2. Middleware applies CSP/security headers, sessions, CSRF, authentication and request logging.
3. Views enforce membership and organizer/voter permissions for that specific fund/request.
4. Services apply transaction and locking rules, and publish domain events through `apps.core.events`.
5. The ledger adapter appends hash-chained rows; verification is provided through the core ledger-status port.
6. Views render private fund/request screens, notifications and messages.

## Where do I find…?

| Concern | Location |
|---|---|
| Shared money, time and event helpers | `apps/core/` |
| User model and authentication | `apps/accounts/` |
| Private purses, shares, membership and invites | `apps/funds/` |
| Contributions and Novac provider contract | `apps/payments/` |
| Withdrawal requests, votes and payout lifecycle | `apps/approvals/` |
| Hash-chained history and verification | `apps/ledger/` |
| Global URL routing and settings | `config/` |
| Server-rendered screens | `templates/<app>/` |
| App tests | `apps/<app>/tests/` |
| End-to-end tests | `tests/e2e/` |
| Product rules | `docs/FLOW_SPEC.md` |
| Local setup and provider boundaries | `README.md`, `NOVAC_ASSUMPTIONS.md` |

## Delivery status

Part A is implemented in the workspace: private funds, categories, member caps, shares, paid-share eligibility, organizer-only filing and roster locking. Parts B–E remain pending implementation. Database migrations must be reviewed and applied only after branching the Neon database.
