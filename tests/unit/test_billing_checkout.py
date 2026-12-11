"""Unit tests for Stripe Checkout / Portal helpers and plan sync."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

pytestmark = pytest.mark.django_db


@pytest.fixture()
def tenant():
    from apps.tenants.models import Tenant

    return Tenant.objects.create(name="Checkout Co", slug="checkout", schema_name="checkout")


@pytest.fixture()
def subscription(tenant):
    from apps.billing.models import Plan, Subscription

    plan = Plan.objects.create(
        slug="starter",
        name="Starter",
        stripe_price_id="price_starter",
    )
    return Subscription.objects.create(
        tenant=tenant,
        plan=plan,
        stripe_customer_id="pending_abc",
        status=Subscription.Status.TRIALING,
    )


def test_create_checkout_session_creates_customer_and_session(tenant, subscription, settings):
    settings.STRIPE_SECRET_KEY = "sk_test_x"
    from services.billing import BillingService

    fake_customer = {"id": "cus_real"}
    fake_session = {"id": "cs_123", "url": "https://checkout.stripe.test/cs_123"}

    with patch("services.billing.stripe_client.get_stripe") as get_stripe:
        stripe = MagicMock()
        stripe.Customer.create.return_value = fake_customer
        stripe.checkout.Session.create.return_value = fake_session
        get_stripe.return_value = stripe

        result = BillingService.create_checkout_session(tenant, price_id="price_starter")

    assert result["checkout_url"] == fake_session["url"]
    assert result["session_id"] == "cs_123"
    subscription.refresh_from_db()
    assert subscription.stripe_customer_id == "cus_real"


def test_subscription_created_links_plan_and_syncs_flags(tenant, subscription, settings):
    settings.PLAN_FEATURE_FLAGS = {
        "starter": {"api_access": True, "advanced_analytics": False},
    }
    from apps.billing.models import Plan
    from services.billing import BillingService

    subscription.stripe_customer_id = "cus_link"
    subscription.save()
    Plan.objects.filter(slug="starter").update(stripe_price_id="price_starter")

    with patch("services.features.FeatureService.sync_plan_flags") as sync:
        BillingService.process_event(
            "customer.subscription.created",
            {
                "object": {
                    "id": "sub_new",
                    "customer": "cus_link",
                    "status": "active",
                    "items": {"data": [{"price": {"id": "price_starter"}}]},
                }
            },
        )

    subscription.refresh_from_db()
    assert subscription.stripe_subscription_id == "sub_new"
    assert subscription.stripe_price_id == "price_starter"
    assert subscription.plan is not None
    assert subscription.plan.slug == "starter"
    sync.assert_called_once_with(tenant)


def test_trial_ending_dispatches_email(tenant, subscription):
    from services.billing import BillingService

    subscription.stripe_subscription_id = "sub_trial"
    subscription.save()

    with patch("apps.billing.tasks.send_trial_ending_email.delay") as delay:
        BillingService.process_event(
            "customer.subscription.trial_will_end",
            {"object": {"id": "sub_trial", "trial_end": None}},
        )

    delay.assert_called_once()
    assert delay.call_args.args[0] == str(tenant.pk)
