from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from apps.funds.models import Fund, Membership
from apps.core.events import get_event_recorder, record_fund_event


class Command(BaseCommand):
    help = "Create a sample offline demo fund and users."

    def handle(self, *args, **options):
        User = get_user_model()
        owner, _ = User.objects.get_or_create(username="demo-organizer", defaults={"first_name": "Ayo", "email": "demo-organizer@example.invalid"})
        if owner.email != "demo-organizer@example.invalid":
            owner.email = "demo-organizer@example.invalid"
            owner.save(update_fields=["email"])
        fund, created = Fund.objects.get_or_create(name="OAU Hall Week", defaults={"category": Fund.Category.GENERATOR_FUEL, "target_kobo": 5000000, "balance_kobo": 2750000, "admin": owner, "member_cap": 8})
        Membership.objects.get_or_create(fund=fund, user=owner, defaults={"share_kobo": 833334})
        for n in range(1, 6):
            demo_email = f"demo{n}@example.invalid"
            user, _ = User.objects.get_or_create(username=f"demo-member-{n}", defaults={"first_name": f"Member{n}", "email": demo_email})
            if user.email != demo_email:
                user.email = demo_email
                user.save(update_fields=["email"])
            Membership.objects.get_or_create(fund=fund, user=user)
        memberships = list(fund.memberships.order_by("joined_at", "pk"))
        equal, leftover = divmod(fund.target_kobo, len(memberships))
        for index, membership in enumerate(memberships):
            membership.share_kobo = equal + (1 if index < leftover else 0)
        Membership.objects.bulk_update(memberships, ["share_kobo"])
        if created:
            record_fund_event(get_event_recorder(), fund_id=fund.pk, event_type="demo_seeded", payload={"balance_kobo": fund.balance_kobo})
        self.stdout.write(self.style.SUCCESS(f"Demo fund ready: /funds/{fund.pk}/ (offline only)"))
