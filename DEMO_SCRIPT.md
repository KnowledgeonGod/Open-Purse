# Three-minute shared-purse demo

This script describes the new hostel shared-purse flow. Payouts are **SIMULATED**: no bank transfer occurs. Run `python manage.py seed_demo` only after Part E is complete; it will print temporary demo logins to the terminal and create clearly marked demo payment records.

1. Log in as the organizer and show the private fund: target, each member's share and paid status, remaining balance, invite controls and activity ledger.
2. Log out and sign in as three roommates. Show each share marked paid, then file a withdrawal with its reason, masked destination and required quote attachment.
3. Show the fixed eligible voter list. Approve as all three roommates; show the waiting-period countdown and the simulated payout label. Optionally freeze before the period ends to demonstrate cleared votes.
4. After due processing, show one simulated payout, upload the receipt as organizer, and verify the ledger chain.
5. In the disposable demo database only, alter a ledger payload and refresh verification to show the tamper warning.

For local processing run `python manage.py process_due_payouts`; page loads also trigger the due check. Novac contributions are separate real test transactions and should not be described as simulated. Never use live credentials in this demo.
