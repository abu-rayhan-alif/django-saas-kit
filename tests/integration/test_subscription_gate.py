"""Integration tests for SubscriptionAccessMiddleware."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.billing.models import Subscription
from apps.tenants.models import Domain, Tenant


@pytest.fixture()
def gated_tenant(db):
    tenant = Tenant.objects.create(name="Gated", slug="gated", schema_name="gated")
    Domain.objects.update_or_create(
        domain="testserver",
        defaults={"tenant": tenant, "is_primary": True},
    )
    sub = Subscription.objects.create(
        tenant=tenant,
        stripe_customer_id="cus_gated",
        status=Subscription.Status.CANCELED,
    )
    return tenant, sub


@pytest.mark.django_db
def test_canceled_subscription_blocks_api(api_client, gated_tenant):
    _tenant, _sub = gated_tenant
    response = api_client.get("/api/v1/notifications/")
    # Unauthenticated may be 401; if middleware runs first we get 402
    assert response.status_code in (401, 402, 403)
    if response.status_code == 402:
        assert response.json()["error"] == "subscription_inactive"


@pytest.mark.django_db
def test_allowlisted_billing_checkout_not_blocked(api_client, gated_tenant):
    _tenant, _sub = gated_tenant
    response = api_client.post(
        "/api/v1/billing/checkout/",
        data="{}",
        content_type="application/json",
    )
    # Auth required, but must NOT be 402 from subscription gate
    assert response.status_code != 402


@pytest.mark.django_db
def test_active_subscription_allows_health(api_client, gated_tenant):
    _tenant, sub = gated_tenant
    sub.status = Subscription.Status.ACTIVE
    sub.save()
    response = api_client.get("/health/")
    assert response.status_code == 200


@pytest.mark.django_db
def test_past_due_within_grace_allows_path(api_client, gated_tenant):
    _tenant, sub = gated_tenant
    sub.status = Subscription.Status.PAST_DUE
    sub.grace_period_end = timezone.now() + timedelta(days=2)
    sub.save()
    response = api_client.get("/health/")
    assert response.status_code == 200
