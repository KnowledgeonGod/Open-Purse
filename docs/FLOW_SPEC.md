# Open Purse shared-purse flow specification

## Product and roles

Open Purse is a private shared purse for hostel rooms and blocks. An **organizer** creates the fund, invites roommates, pays their own assigned share like any member, and files withdrawal requests. The organizer never votes on their own request. A **member** joins by invite and may vote only after successful payments to that fund total at least the member's full assigned share. No one appoints voters.

## Fund setup and roster

A fund has a name, category (`light`, `generator fuel`, `water`, `gas`, `cleaning`, or `other`), target in naira, roommate cap (default 8 invited members, excluding the organizer), optional future Africa/Lagos deadline, share per member and a payout waiting period (default 24 hours, configurable from 1 minute to 7 days). The fund is private; non-members receive 404. Invite previews disclose only fund name, category and organizer name. The organizer may disable or regenerate the invite. Joining stops when the roommate cap is reached.

Shares are equal by default. Convert target naira to whole kobo once, divide by current roster count (organizer plus joined roommates), then assign the remainder one kobo at a time ordered by `joined_at`, then membership ID. Before the first roommate successfully pays, the organizer may configure custom member shares in whole kobo; custom values are fixed and the remaining target is equally split among non-custom shares with the same leftover rule. The organizer's own payment does not lock the roster. Shares and roster lock when the first non-organizer member successfully pays. Post-lock roster changes require approval of all current members; that mechanism is deferred unless explicitly scheduled.

## Request lifecycle

```text
PENDING_APPROVAL -> APPROVED_WAITING -> PAYOUT_PENDING -> PAID | PAYOUT_FAILED
PENDING_APPROVAL -> REJECTED | CANCELLED | EXPIRED
APPROVED_WAITING -> FROZEN -> fresh PENDING_APPROVAL (votes cleared)
```

Only the organizer files a request. It includes a naira amount, reason, bank and account number. The account number is verified with Novac; the returned account name is stored and shown to members while the account number is masked. No quote or receipt upload is required. One open request is allowed per fund. A rejected request cannot be refiled with the same amount and destination for 24 hours. Editing amount or destination clears votes and snapshots eligible voters again.

The request snapshots all members who have fully paid their share, excluding the organizer. Later payers and joiners are not in that request's electorate. At least one eligible voter is required. Every snapshotted voter must approve; one rejection rejects immediately. Each voter votes once, and may change the vote only while pending. The organizer cannot vote, enforced by service logic and a database constraint where supported.

## Balance and reservations

Available balance is:

```text
successful settled contributions - paid payouts - approved-but-unpaid reservations
```

Approval reserves the request amount. Requests cannot reserve more than available; all calculations and transitions use atomic transactions and row locks. A payout is created once, after the configured waiting period. During that period an eligible voter may freeze it; a freeze clears all votes and returns it to fresh approval. Pending approval requests expire after 48 hours. Approved waiting requests expire if unpaid after 7 days. Expiry releases the reservation.

Payouts stay visibly **SIMULATED** until Novac docs and test calls establish that test-mode payouts work. A simulated payout is not a bank transfer.

## Notifications

Each specified event sends email through Django's mail framework and creates an in-app notification: request filed, vote cast, approved, payout released, rejected, frozen, expired, and payment received. Delivery failures are logged without failing the action; the in-app notice remains. Email includes fund, actor, amount, reason, destination account name and masked account number, next step and a request link, never credentials or full account numbers. Local email uses the console backend. Organizer nudges are limited to each pending voter once per six hours.

## Ledger and authorization

The hash-chained ledger records fund creation, member join, successful/reversed payment, request filing with voter snapshot, vote, request edit/reset, approval, waiting period, freeze, payout success/failure, expiry, rejection and cancellation. Every fund/request/notification endpoint enforces membership and organizer/voter scope. POSTs require CSRF; vote/nudge/request actions are rate-limited. The browser never confirms a payment: the server verifies Novac before crediting.

## Processing

`python manage.py process_due_payouts` expires overdue requests and releases due approved payouts idempotently. Fund and request page loads invoke the same processor for local use without a worker. In deployment, a Render cron job should run that command on a short interval using the web service's environment.

## Deferred

No majority fallback, cancellation refunds, password re-entry, member identity flag, direct bill payment, real SMTP setup, or real Novac payouts. Post-lock roster changes requiring unanimous approval remain deferred unless scheduled separately.
