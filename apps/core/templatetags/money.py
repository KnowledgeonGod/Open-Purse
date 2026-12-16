from django import template

from apps.core.money import kobo_to_naira

register = template.Library()


@register.filter
def naira(amount_kobo):
    try:
        return f"{kobo_to_naira(int(amount_kobo)):,.2f}"
    except (TypeError, ValueError):
        return "0.00"
