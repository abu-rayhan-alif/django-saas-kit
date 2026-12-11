"""Integration tests for tenant CRUD API."""

from __future__ import annotations

import json

import pytest
from django.contrib.auth import get_user_model

from apps.billing.models import Subscription
from apps.rbac.models import RoleChoices, UserTenantRole
from apps.tenants.models import Tenant

User = get_user_model()

TENANTS_URL = "/api/v1/tenants/"
TOKEN_URL = "/api/v1/auth/token/"


def _post_json(client, url: str, payload: dict, **headers):
    return client.post(
        url, data=json.dumps(payload), content_type="application/json", **headers
    )


def _patch_json(client, url: str, payload: dict, **headers):
    return client.patch(
        url, data=json.dumps(payload), content_type="application/json", **headers
    )


def _auth_headers(client, user, password: str = "StrongPass123!") -> dict:
    response = _post_json(
        client, TOKEN_URL, {"username": user.username, "password": password}
    )
    assert response.status_code == 200, response.json()
    return {"HTTP_AUTHORIZATION": f"Bearer {response.json()['access']}"}


@pytest.fixture()
def user(db):
    return User.objects.create_user(
        username="tenantapi",
        password="StrongPass123!",
        email="tenantapi@example.com",
    )


@pytest.mark.django_db
def test_list_tenants_returns_memberships(api_client, user):
    headers = _auth_headers(api_client, user)
    response = api_client.get(TENANTS_URL, **headers)
    assert response.status_code == 200
    # Autouse fixture assigns user to the test tenant
    assert len(response.json()) >= 1


@pytest.mark.django_db
def test_create_tenant_assigns_owner_and_subscription(api_client, user):
    headers = _auth_headers(api_client, user)
    response = _post_json(
        api_client,
        TENANTS_URL,
        {"name": "Acme Corp", "schema_name": "acme-corp", "domain": "acme-corp.localhost"},
        **headers,
    )
    assert response.status_code == 201, response.json()
    data = response.json()
    assert data["name"] == "Acme Corp"
    assert data["schema_name"] == "acme-corp"
    assert any(d["domain"] == "acme-corp.localhost" for d in data["domains"])

    tenant = Tenant.objects.get(pk=data["id"])
    role = UserTenantRole.objects.get(user=user, tenant=tenant)
    assert role.role == RoleChoices.OWNER
    sub = Subscription.objects.get(tenant=tenant)
    assert sub.status == Subscription.Status.TRIALING
    assert sub.plan is not None
    assert sub.plan.slug == "free"


@pytest.mark.django_db
def test_create_tenant_conflict_on_duplicate_slug(api_client, user):
    headers = _auth_headers(api_client, user)
    payload = {"name": "One", "schema_name": "dup-slug", "domain": "dup1.localhost"}
    assert _post_json(api_client, TENANTS_URL, payload, **headers).status_code == 201
    resp = _post_json(
        api_client,
        TENANTS_URL,
        {"name": "Two", "schema_name": "dup-slug", "domain": "dup2.localhost"},
        **headers,
    )
    assert resp.status_code == 409


@pytest.mark.django_db
def test_retrieve_and_patch_tenant(api_client, user):
    headers = _auth_headers(api_client, user)
    created = _post_json(
        api_client,
        TENANTS_URL,
        {"name": "Beta", "schema_name": "beta-co", "domain": "beta-co.localhost"},
        **headers,
    ).json()
    tenant_id = created["id"]

    get_resp = api_client.get(f"{TENANTS_URL}{tenant_id}/", **headers)
    assert get_resp.status_code == 200
    assert get_resp.json()["name"] == "Beta"

    patch_resp = _patch_json(
        api_client, f"{TENANTS_URL}{tenant_id}/", {"name": "Beta Renamed"}, **headers
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["name"] == "Beta Renamed"


@pytest.mark.django_db
def test_member_cannot_patch_tenant(api_client, user):
    headers = _auth_headers(api_client, user)
    created = _post_json(
        api_client,
        TENANTS_URL,
        {"name": "Gamma", "schema_name": "gamma-co", "domain": "gamma-co.localhost"},
        **headers,
    ).json()
    tenant = Tenant.objects.get(pk=created["id"])
    UserTenantRole.objects.filter(user=user, tenant=tenant).update(role=RoleChoices.MEMBER)

    patch_resp = _patch_json(
        api_client, f"{TENANTS_URL}{tenant.pk}/", {"name": "Nope"}, **headers
    )
    assert patch_resp.status_code == 403
