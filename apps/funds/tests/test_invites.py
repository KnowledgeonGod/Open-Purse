import re
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from apps.funds.models import Fund, Membership

User = get_user_model()


@pytest.fixture
def invite_fund(db):
    organizer = User.objects.create_user(username="organizer", first_name="Organized")
    fund = Fund.objects.create(name="Builders Jam", category=Fund.Category.WATER, purpose="Build together", target_kobo=100000, admin=organizer, invite_code="BUILDJAM")
    Membership.objects.create(fund=fund, user=organizer, share_kobo=fund.target_kobo)
    return fund


@pytest.mark.django_db
def test_invite_get_shows_fund_details_and_auth_buttons(client, invite_fund):
    response = client.get("/join/BUILDJAM/")
    assert response.status_code == 200
    assert b"Builders Jam" in response.content
    assert b"Water" in response.content
    assert b"Build together" not in response.content
    assert b"Organized" in response.content
    assert b"Sign up" in response.content and b"Log in" in response.content


@pytest.mark.django_db
def test_logged_in_user_joins_with_post_and_duplicate_is_idempotent(client, invite_fund):
    user = User.objects.create_user(username="joiner", password="pass12345")
    client.force_login(user)
    assert client.get("/join/BUILDJAM/").status_code == 200
    assert client.post("/join/BUILDJAM/").status_code == 302
    assert client.post("/join/BUILDJAM/").status_code == 302
    assert Membership.objects.filter(fund=invite_fund, user=user).count() == 1


@pytest.mark.django_db
def test_invite_join_post_requires_csrf_and_fund_page_offers_copy_link(invite_fund):
    from django.test import Client

    user = User.objects.create_user(username="csrfjoiner", password="pass12345")
    client = Client(enforce_csrf_checks=True)
    client.force_login(user)
    response = client.get("/join/BUILDJAM/")
    assert response.status_code == 200
    assert client.post("/join/BUILDJAM/").status_code == 403
    csrf_token = client.cookies["csrftoken"].value
    assert client.post("/join/BUILDJAM/", HTTP_X_CSRFTOKEN=csrf_token).status_code == 302

    membership = Membership.objects.get(fund=invite_fund, user=user)
    detail = client.get(f"/funds/{membership.fund_id}/")
    assert b"Copy link" in detail.content
    assert re.search(rb'id="invite-link"[^>]*value="http://testserver/join/BUILDJAM/"', detail.content)


@pytest.mark.django_db
def test_signup_from_invite_automatically_joins_private_fund(client, invite_fund):
    client.get("/join/BUILDJAM/")
    response = client.post("/accounts/signup/?next=/join/BUILDJAM/", {
        "username": "newmember", "first_name": "New", "last_name": "Member",
        "email": "new@example.test", "password1": "LongPass123!", "password2": "LongPass123!",
        "next": "/join/BUILDJAM/",
    })
    user = User.objects.get(username="newmember")
    assert response.status_code == 302
    assert response["Location"] == f"/funds/{invite_fund.pk}/"
    assert Membership.objects.filter(fund=invite_fund, user=user).exists()
    assert user.first_name == "New"
    assert user.last_name == "Member"
    assert client.get(response["Location"]).status_code == 200


@pytest.mark.django_db
def test_login_from_invite_automatically_joins(client, invite_fund):
    user = User.objects.create_user(username="returning", password="LongPass123!")
    client.get("/join/BUILDJAM/")
    response = client.post("/accounts/login/?next=/join/BUILDJAM/", {
        "username": "returning", "password": "LongPass123!", "next": "/join/BUILDJAM/",
    })
    assert response.status_code == 302
    assert response["Location"] == f"/funds/{invite_fund.pk}/"
    assert Membership.objects.filter(fund=invite_fund, user=user).exists()


@pytest.mark.django_db
def test_invalid_disabled_and_expired_invites_are_friendly(client, invite_fund):
    assert client.get("/join/NOPE/").status_code == 404
    invite_fund.invite_enabled = False
    invite_fund.save(update_fields=["invite_enabled"])
    assert client.get("/join/BUILDJAM/").status_code == 410
    invite_fund.invite_enabled = True
    invite_fund.invite_expires_at = timezone.now() - timedelta(seconds=1)
    invite_fund.save(update_fields=["invite_enabled", "invite_expires_at"])
    assert client.get("/join/BUILDJAM/").status_code == 410


@pytest.mark.django_db
def test_private_fund_is_hidden_until_member_joins(client, invite_fund):
    user = User.objects.create_user(username="privatejoiner", password="pass12345")
    client.force_login(user)
    assert client.get(f"/funds/{invite_fund.pk}/").status_code == 404
    client.post("/join/BUILDJAM/")
    assert client.get(f"/funds/{invite_fund.pk}/").status_code == 200


@pytest.mark.django_db
def test_signup_rejects_external_next(client):
    response = client.post("/accounts/signup/", {
        "username": "safeuser", "first_name": "Safe", "last_name": "User",
        "password1": "LongPass123!", "password2": "LongPass123!",
        "next": "https://evil.example/",
    })
    assert response["Location"] == "/"


@pytest.mark.django_db
def test_signup_requires_first_and_last_name(client):
    response = client.post("/accounts/signup/", {
        "username": "nameless", "email": "nameless@example.test",
        "password1": "LongPass123!", "password2": "LongPass123!",
    })
    assert response.status_code == 200
    assert "first_name" in response.context["form"].errors
    assert "last_name" in response.context["form"].errors
    assert not User.objects.filter(username="nameless").exists()
