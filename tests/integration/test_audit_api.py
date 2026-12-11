"""Integration tests for audit log HTTP endpoints."""

from __future__ import annotations

import json

import pytest
from django.contrib.auth import get_user_model

from apps.audit.models import AuditLog
from apps.rbac.models import RoleChoices, UserTenantRole
from apps.tenants.models import Tenant
from services.audit import AuditService

User = get_user_model()
AUDIT_URL = "/api/v1/audit-logs/"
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
def audit_setup(db):
    tenant = Tenant.objects.get(slug="test")
    owner = User.objects.create_user(
        username="audit_owner",
        password="StrongPass123!",
        email="audit_owner@example.com",
    )
    member = User.objects.create_user(
        username="audit_member",
        password="StrongPass123!",
        email="audit_member@example.com",
    )
    UserTenantRole.objects.update_or_create(
        user=owner, tenant=tenant, defaults={"role": RoleChoices.OWNER}
    )
    UserTenantRole.objects.update_or_create(
        user=member, tenant=tenant, defaults={"role": RoleChoices.MEMBER}
    )
    AuditService.log(
        AuditLog.Action.ROLE_ASSIGNED,
        tenant=tenant,
        actor=owner,
        resource_type="User",
        resource_id=str(member.pk),
        metadata={"role": "member"},
    )
    return tenant, owner, member


@pytest.mark.django_db
def test_owner_can_list_audit_logs(api_client, audit_setup):
    _tenant, owner, _member = audit_setup
    headers = _auth_headers(api_client, owner)
    response = api_client.get(AUDIT_URL, **headers)
    assert response.status_code == 200
    payload = response.json()
    results = payload["results"] if isinstance(payload, dict) and "results" in payload else payload
    assert len(results) >= 1


@pytest.mark.django_db
def test_member_cannot_list_audit_logs(api_client, audit_setup):
    _tenant, _owner, member = audit_setup
    headers = _auth_headers(api_client, member)
    response = api_client.get(AUDIT_URL, **headers)
    assert response.status_code == 403


@pytest.mark.django_db
def test_audit_filter_by_action(api_client, audit_setup):
    _tenant, owner, _member = audit_setup
    headers = _auth_headers(api_client, owner)
    response = api_client.get(f"{AUDIT_URL}?action=role_assigned", **headers)
    assert response.status_code == 200
    payload = response.json()
    results = payload["results"] if isinstance(payload, dict) and "results" in payload else payload
    assert all(item["action"] == "role_assigned" for item in results)
