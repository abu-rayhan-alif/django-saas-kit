"""Integration tests for invitation HTTP endpoints."""

from __future__ import annotations

import json

import pytest
from django.contrib.auth import get_user_model

from apps.invitations.models import TenantInvitation
from apps.rbac.models import RoleChoices, UserTenantRole
from apps.tenants.models import Tenant

User = get_user_model()
INVITATIONS_URL = "/api/v1/invitations/"
TOKEN_URL = "/api/v1/auth/token/"


def _post_json(client, url, payload, **headers):
    return client.post(
        url, data=json.dumps(payload), content_type="application/json", **headers
    )


def _auth_headers(client, user, password="StrongPass123!"):
    resp = _post_json(client, TOKEN_URL, {"username": user.username, "password": password})
    assert resp.status_code == 200, resp.json()
    return {"HTTP_AUTHORIZATION": f"Bearer {resp.json()['access']}"}


@pytest.fixture()
def owner(db):
    user = User.objects.create_user(
        username="inv_owner",
        password="StrongPass123!",
        email="inv_owner@example.com",
    )
    tenant = Tenant.objects.get(slug="test")
    UserTenantRole.objects.update_or_create(
        user=user, tenant=tenant, defaults={"role": RoleChoices.OWNER}
    )
    return user, tenant


@pytest.mark.django_db
def test_owner_can_create_and_list_invitation(api_client, owner):
    user, _tenant = owner
    headers = _auth_headers(api_client, user)

    create = _post_json(
        api_client,
        INVITATIONS_URL,
        {"email": "newhire@example.com", "role": "member"},
        **headers,
    )
    assert create.status_code == 201, create.json()
    invitation = TenantInvitation.objects.get(email="newhire@example.com")

    listing = api_client.get(INVITATIONS_URL, **headers)
    assert listing.status_code == 200
    assert any(item["id"] == str(invitation.pk) for item in listing.json())


@pytest.mark.django_db
def test_accept_invitation_joins_tenant(api_client, owner):
    from tests import suppress_auto_tenant

    owner_user, tenant = owner
    headers = _auth_headers(api_client, owner_user)
    assert (
        _post_json(
            api_client,
            INVITATIONS_URL,
            {"email": "joiner@example.com", "role": "member"},
            **headers,
        ).status_code
        == 201
    )
    invitation = TenantInvitation.objects.get(email="joiner@example.com")

    # Avoid autouse fixture assigning the invitee to the test tenant already.
    suppress_auto_tenant.active = True
    try:
        invitee = User.objects.create_user(
            username="joiner",
            password="StrongPass123!",
            email="joiner@example.com",
        )
    finally:
        suppress_auto_tenant.active = False

    invitee_headers = _auth_headers(api_client, invitee)
    accept = api_client.post(
        f"{INVITATIONS_URL}{invitation.token}/accept/",
        data="{}",
        content_type="application/json",
        **invitee_headers,
    )
    assert accept.status_code == 200, accept.json()
    assert UserTenantRole.objects.filter(
        user=invitee, tenant=tenant, role=RoleChoices.MEMBER
    ).exists()


@pytest.mark.django_db
def test_revoke_invitation(api_client, owner):
    user, _tenant = owner
    headers = _auth_headers(api_client, user)
    created = _post_json(
        api_client,
        INVITATIONS_URL,
        {"email": "revoke@example.com", "role": "member"},
        **headers,
    ).json()
    invitation_id = created["id"]

    revoke = api_client.delete(f"{INVITATIONS_URL}{invitation_id}/revoke/", **headers)
    assert revoke.status_code == 204
    inv = TenantInvitation.objects.get(pk=invitation_id)
    assert inv.status == TenantInvitation.Status.REVOKED


@pytest.mark.django_db
def test_public_invitation_detail(api_client, owner):
    user, _tenant = owner
    headers = _auth_headers(api_client, user)
    assert (
        _post_json(
            api_client,
            INVITATIONS_URL,
            {"email": "public@example.com", "role": "admin"},
            **headers,
        ).status_code
        == 201
    )
    invitation = TenantInvitation.objects.get(email="public@example.com")

    detail = api_client.get(f"{INVITATIONS_URL}{invitation.token}/")
    assert detail.status_code == 200
    assert detail.json()["email"] == "public@example.com"
