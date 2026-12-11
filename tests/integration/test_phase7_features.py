"""Integration tests for Phase 7 medium/low features."""

from __future__ import annotations

import json

import pytest
from django.contrib.auth import get_user_model
from services.auth import ApiKeyService, EmailVerificationService

User = get_user_model()

VERIFY_CONFIRM_URL = "/api/v1/auth/verify-email/confirm/"
API_KEYS_URL = "/api/v1/auth/api-keys/"
EXPORT_URL = "/api/v1/users/me/export/"
USER_CREATE_URL = "/api/v1/users/create/"
METRICS_URL = "/metrics/"
TOKEN_URL = "/api/v1/auth/token/"


@pytest.fixture()
def user(db):
    return User.objects.create_user(
        username="phase7user",
        password="StrongPass123!",
        email="phase7user@example.com",
    )


def _post_json(client, url, payload, **extra):
    return client.post(
        url,
        data=json.dumps(payload),
        content_type="application/json",
        **extra,
    )


def _auth_headers(client, user, password: str = "StrongPass123!") -> dict:
    resp = _post_json(client, TOKEN_URL, {"username": user.username, "password": password})
    assert resp.status_code == 200, resp.json()
    return {"HTTP_AUTHORIZATION": f"Bearer {resp.json()['access']}"}


@pytest.mark.django_db
def test_verify_email_confirm_sets_flag(api_client):
    user = User.objects.create_user(
        username="verifyme",
        email="verifyme@example.com",
        password="StrongPass123!",
    )
    uid = EmailVerificationService._make_uid(user)
    token = EmailVerificationService.make_token(user)

    resp = _post_json(api_client, VERIFY_CONFIRM_URL, {"uid": uid, "token": token})
    assert resp.status_code == 200, resp.json()

    from apps.users.models import UserProfile

    profile = UserProfile.objects.get(user=user)
    assert profile.email_verified is True


@pytest.mark.django_db
def test_users_create_returns_410(api_client):
    resp = _post_json(
        api_client,
        USER_CREATE_URL,
        {"email": "x@example.com", "username": "x", "password": "StrongPass123!"},
    )
    assert resp.status_code == 410
    assert "/api/v1/auth/register/" in resp.json()["detail"]


@pytest.mark.django_db
def test_metrics_endpoint_returns_200(api_client):
    resp = api_client.get(METRICS_URL)
    assert resp.status_code == 200
    assert b"http_requests_total" in resp.content or resp.content.startswith(b"#")


@pytest.mark.django_db
def test_gdpr_export_returns_user_snapshot(api_client, user):
    headers = _auth_headers(api_client, user)
    resp = api_client.get(EXPORT_URL, **headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["user"]["email"] == user.email
    assert "tenant_roles" in data
    assert "notifications" in data


@pytest.mark.django_db
def test_api_key_create_and_list(api_client, user):
    from apps.rbac.models import RoleChoices, UserTenantRole
    from apps.tenants.models import Tenant

    tenant = Tenant.objects.get(slug="test")
    UserTenantRole.objects.filter(user=user, tenant=tenant).update(role=RoleChoices.OWNER)

    headers = _auth_headers(api_client, user)
    resp = _post_json(api_client, API_KEYS_URL, {"name": "CI key"}, **headers)
    assert resp.status_code == 201, resp.json()
    body = resp.json()
    assert "key" in body
    assert body["key_prefix"]

    list_resp = api_client.get(API_KEYS_URL, **headers)
    assert list_resp.status_code == 200
    assert len(list_resp.json()) >= 1

    # Service-level auth sanity check
    user2, tenant2 = ApiKeyService.authenticate(body["key"])
    assert user2.pk == user.pk
    assert tenant2.pk == tenant.pk