import re
from pathlib import Path

import pytest
from django.conf import settings
from django.test import override_settings


@pytest.mark.django_db
@override_settings(
    PAYMENT_PROVIDER="novac",
    NOVAC_CHECKOUT_ORIGINS=["https://checkout.novacpayment.com"],
)
def test_content_security_policy_allows_self_and_configured_novac_checkout(client):
    response = client.get("/accounts/login/")

    directives = {
        directive.split()[0]: directive.split()[1:]
        for directive in response["Content-Security-Policy"].split(";")
    }
    assert directives["form-action"] == ["'self'", "https://checkout.novacpayment.com"]
    assert directives["style-src"] == ["'self'"]


def test_templates_have_no_inline_event_handlers_or_styles():
    templates_dir = Path(settings.BASE_DIR) / "templates"
    event_handler = re.compile(r"<[^>]*\bon[a-z]+\s*=", re.IGNORECASE | re.DOTALL)
    inline_style_attribute = re.compile(r"<[^>]*\bstyle\s*=", re.IGNORECASE | re.DOTALL)
    inline_style_block = re.compile(r"<\s*style\b", re.IGNORECASE)

    violations = []
    for template in templates_dir.rglob("*.html"):
        source = template.read_text(encoding="utf-8")
        if event_handler.search(source):
            violations.append(f"{template}: inline event handler")
        if inline_style_attribute.search(source) or inline_style_block.search(source):
            violations.append(f"{template}: inline style")

    assert violations == []
