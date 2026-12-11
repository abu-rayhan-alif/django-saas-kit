"""Billing use-cases — no HTTP dependencies."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING, Any

import structlog
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from services.exceptions import NotFoundServiceError, ValidationServiceError

if TYPE_CHECKING:
    from apps.billing.models import Plan, Subscription
    from apps.tenants.models import Tenant

log = structlog.get_logger(__name__)

_GRACE_PERIOD_DAYS = 7


class BillingService:
    """Processes Stripe webhook events and creates Checkout / Portal sessions."""

    @staticmethod
    def process_event(event_type: str, event_data: dict[str, Any]) -> None:
        """Dispatch a Stripe event to the appropriate handler."""
        handlers = {
            "customer.subscription.created": BillingService._on_subscription_created,
            "customer.subscription.updated": BillingService._on_subscription_updated,
            "customer.subscription.deleted": BillingService._on_subscription_canceled,
            "invoice.payment_succeeded": BillingService._on_payment_succeeded,
            "invoice.payment_failed": BillingService._on_payment_failed,
            "customer.subscription.trial_will_end": BillingService._on_trial_ending,
        }
        handler = handlers.get(event_type)
        if handler:
            handler(event_data)
        else:
            log.warning("billing.unhandled_event_type", event_type=event_type)

    # ------------------------------------------------------------------
    # Checkout / Portal
    # ------------------------------------------------------------------

    @staticmethod
    def ensure_stripe_customer(tenant: Tenant, *, email: str = "") -> Subscription:
        """
        Ensure the tenant has a Subscription row with a real Stripe customer id.

        Replaces ``pending_*`` placeholder customer ids created at tenant provision.
        """
        from apps.billing.models import Subscription  # noqa: PLC0415
        from services.billing.stripe_client import get_stripe  # noqa: PLC0415
        from services.tenants import TenantService  # noqa: PLC0415

        sub = Subscription.objects.filter(tenant=tenant).first()
        if sub is None:
            sub = TenantService.ensure_free_subscription(tenant)

        customer_id = sub.stripe_customer_id or ""
        if customer_id and not customer_id.startswith("pending_"):
            return sub

        stripe = get_stripe()
        customer = stripe.Customer.create(
            email=email or None,
            name=tenant.name,
            metadata={"tenant_id": str(tenant.pk)},
        )
        sub.stripe_customer_id = customer["id"]
        sub.save(update_fields=["stripe_customer_id", "updated_at"])
        return sub

    @staticmethod
    def create_checkout_session(
        tenant: Tenant,
        *,
        price_id: str,
        success_url: str = "",
        cancel_url: str = "",
        customer_email: str = "",
    ) -> dict[str, str]:
        """Create a Stripe Checkout Session for a subscription purchase."""
        from services.billing.stripe_client import get_stripe  # noqa: PLC0415

        price_id = (price_id or "").strip()
        if not price_id:
            raise ValidationServiceError("price_id is required.")

        frontend = getattr(settings, "FRONTEND_URL", "http://localhost:3000").rstrip("/")
        success_url = success_url or f"{frontend}/billing?checkout=success"
        cancel_url = cancel_url or f"{frontend}/billing?checkout=cancel"

        sub = BillingService.ensure_stripe_customer(tenant, email=customer_email)
        stripe = get_stripe()
        session = stripe.checkout.Session.create(
            mode="subscription",
            customer=sub.stripe_customer_id,
            line_items=[{"price": price_id, "quantity": 1}],
            success_url=success_url,
            cancel_url=cancel_url,
            metadata={"tenant_id": str(tenant.pk)},
            client_reference_id=str(tenant.pk),
        )
        return {"checkout_url": session["url"], "session_id": session["id"]}

    @staticmethod
    def create_billing_portal_session(
        tenant: Tenant,
        *,
        return_url: str = "",
        customer_email: str = "",
    ) -> dict[str, str]:
        """Create a Stripe Customer Portal session."""
        from services.billing.stripe_client import get_stripe  # noqa: PLC0415

        return_url = return_url or getattr(
            settings,
            "BILLING_PORTAL_URL",
            f"{getattr(settings, 'FRONTEND_URL', 'http://localhost:3000')}/billing",
        )
        sub = BillingService.ensure_stripe_customer(tenant, email=customer_email)
        if sub.stripe_customer_id.startswith("pending_"):
            raise ValidationServiceError("No Stripe customer is available for this tenant.")

        stripe = get_stripe()
        session = stripe.billing_portal.Session.create(
            customer=sub.stripe_customer_id,
            return_url=return_url,
        )
        return {"portal_url": session["url"]}

    # ------------------------------------------------------------------
    # Handlers
    # ------------------------------------------------------------------

    @staticmethod
    def _on_subscription_created(data: dict[str, Any]) -> None:
        from apps.billing.models import Subscription

        obj = data.get("object", {})
        stripe_sub_id: str = obj.get("id", "")
        customer_id: str = obj.get("customer", "")
        status: str = obj.get("status", "active")
        price_id = BillingService._extract_price_id(obj)

        with transaction.atomic():
            sub = (
                Subscription.objects.select_for_update()
                .filter(stripe_customer_id=customer_id)
                .first()
            )
            if sub is None:
                log.warning("billing.subscription_created_no_tenant", customer_id=customer_id)
                return

            sub.stripe_subscription_id = stripe_sub_id
            sub.status = status
            sub.stripe_price_id = price_id
            BillingService._apply_period(sub, obj)
            BillingService._link_plan(sub, price_id)
            sub.save()
            tenant = sub.tenant

        BillingService._sync_flags(tenant)
        from apps.audit.models import AuditLog  # noqa: PLC0415

        from services.audit import AuditService  # noqa: PLC0415

        AuditService.log(
            AuditLog.Action.SUBSCRIPTION_CREATED,
            tenant=tenant,
            resource_type="Subscription",
            resource_id=str(sub.pk),
            metadata={"status": status, "stripe_sub_id": stripe_sub_id},
        )
        log.info("billing.subscription_created", tenant_id=str(tenant.pk), status=status)

    @staticmethod
    def _on_subscription_updated(data: dict[str, Any]) -> None:
        from apps.billing.models import Subscription

        obj = data.get("object", {})
        stripe_sub_id: str = obj.get("id", "")
        status: str = obj.get("status", "active")
        price_id = BillingService._extract_price_id(obj)

        with transaction.atomic():
            try:
                sub = Subscription.objects.select_for_update().get(
                    stripe_subscription_id=stripe_sub_id
                )
            except Subscription.DoesNotExist:
                log.warning("billing.subscription_not_found", stripe_sub_id=stripe_sub_id)
                return

            sub.status = status
            sub.cancel_at_period_end = obj.get("cancel_at_period_end", False)
            if price_id:
                sub.stripe_price_id = price_id
                BillingService._link_plan(sub, price_id)
            BillingService._apply_period(sub, obj)
            sub.save()
            tenant = sub.tenant

        BillingService._sync_flags(tenant)
        log.info("billing.subscription_updated", tenant_id=str(tenant.pk), status=status)

    @staticmethod
    def _on_subscription_canceled(data: dict[str, Any]) -> None:
        from apps.billing.models import Subscription

        obj = data.get("object", {})
        stripe_sub_id: str = obj.get("id", "")

        with transaction.atomic():
            try:
                sub = Subscription.objects.select_for_update().get(
                    stripe_subscription_id=stripe_sub_id
                )
            except Subscription.DoesNotExist:
                return

            sub.status = Subscription.Status.CANCELED
            sub.grace_period_end = None
            sub.save(update_fields=["status", "grace_period_end", "updated_at"])
            tenant = sub.tenant

        from apps.audit.models import AuditLog  # noqa: PLC0415

        from services.audit import AuditService  # noqa: PLC0415

        AuditService.log(
            AuditLog.Action.SUBSCRIPTION_CANCELED,
            tenant=tenant,
            resource_type="Subscription",
            resource_id=str(sub.pk),
        )
        log.info("billing.subscription_canceled", tenant_id=str(tenant.pk))

    @staticmethod
    def _on_payment_succeeded(data: dict[str, Any]) -> None:
        from apps.billing.models import Subscription

        obj = data.get("object", {})
        stripe_sub_id: str = obj.get("subscription", "")
        if not stripe_sub_id:
            return

        with transaction.atomic():
            try:
                sub = Subscription.objects.select_for_update().get(
                    stripe_subscription_id=stripe_sub_id
                )
            except Subscription.DoesNotExist:
                return

            sub.status = Subscription.Status.ACTIVE
            sub.grace_period_end = None
            sub.save(update_fields=["status", "grace_period_end", "updated_at"])
        log.info("billing.payment_succeeded", tenant_id=str(sub.tenant_id))

    @staticmethod
    def _on_payment_failed(data: dict[str, Any]) -> None:
        from apps.billing.models import Subscription
        from apps.billing.tasks import send_dunning_email

        obj = data.get("object", {})
        stripe_sub_id: str = obj.get("subscription", "")
        if not stripe_sub_id:
            return

        with transaction.atomic():
            try:
                sub = Subscription.objects.select_for_update().get(
                    stripe_subscription_id=stripe_sub_id
                )
            except Subscription.DoesNotExist:
                return

            sub.status = Subscription.Status.PAST_DUE
            sub.grace_period_end = timezone.now() + timedelta(days=_GRACE_PERIOD_DAYS)
            sub.save(update_fields=["status", "grace_period_end", "updated_at"])
            tenant_id = str(sub.tenant_id)
            grace_until = sub.grace_period_end.isoformat()

        send_dunning_email.delay(tenant_id)
        log.info("billing.payment_failed", tenant_id=tenant_id, grace_until=grace_until)

    @staticmethod
    def _on_trial_ending(data: dict[str, Any]) -> None:
        from apps.billing.models import Subscription
        from apps.billing.tasks import send_trial_ending_email

        obj = data.get("object", {})
        stripe_sub_id: str = obj.get("id", "")
        log.info("billing.trial_ending", stripe_sub_id=stripe_sub_id)

        if not stripe_sub_id:
            return

        try:
            sub = Subscription.objects.select_related("tenant").get(
                stripe_subscription_id=stripe_sub_id
            )
        except Subscription.DoesNotExist:
            log.warning("billing.trial_ending_subscription_not_found", stripe_sub_id=stripe_sub_id)
            return

        import datetime

        days_remaining = 3
        trial_end = sub.trial_end
        if trial_end is None and obj.get("trial_end"):
            trial_end = datetime.datetime.fromtimestamp(obj["trial_end"], tz=datetime.UTC)
        if trial_end is not None:
            delta = trial_end - timezone.now()
            days_remaining = max(0, delta.days)

        send_trial_ending_email.delay(str(sub.tenant_id), days_remaining=days_remaining)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_price_id(obj: dict[str, Any]) -> str:
        items = (obj.get("items") or {}).get("data") or [{}]
        price = (items[0] or {}).get("price") or {}
        if isinstance(price, str):
            return price
        return str(price.get("id", "") or "")

    @staticmethod
    def _resolve_plan(stripe_price_id: str) -> Plan | None:
        from apps.billing.models import Plan  # noqa: PLC0415

        if not stripe_price_id:
            return None
        return Plan.objects.filter(stripe_price_id=stripe_price_id, is_active=True).first()

    @staticmethod
    def _link_plan(sub: Subscription, stripe_price_id: str) -> None:
        plan = BillingService._resolve_plan(stripe_price_id)
        if plan is not None:
            sub.plan = plan

    @staticmethod
    def _sync_flags(tenant: Tenant) -> None:
        from services.features import FeatureService  # noqa: PLC0415

        try:
            FeatureService.sync_plan_flags(tenant)
        except Exception:  # noqa: BLE001
            log.exception("billing.sync_plan_flags_failed", tenant_id=str(tenant.pk))

    @staticmethod
    def _apply_period(sub: Subscription, obj: dict[str, Any]) -> None:
        import datetime

        start_ts = obj.get("current_period_start")
        end_ts = obj.get("current_period_end")
        trial_end_ts = obj.get("trial_end")

        if start_ts:
            sub.current_period_start = datetime.datetime.fromtimestamp(start_ts, tz=datetime.UTC)
        if end_ts:
            sub.current_period_end = datetime.datetime.fromtimestamp(end_ts, tz=datetime.UTC)
        if trial_end_ts:
            sub.trial_end = datetime.datetime.fromtimestamp(trial_end_ts, tz=datetime.UTC)

    @staticmethod
    def require_tenant_subscription(tenant: Tenant | None) -> Subscription:
        from apps.billing.models import Subscription  # noqa: PLC0415

        if tenant is None:
            raise ValidationServiceError("Tenant context required.")
        try:
            return tenant.subscription
        except Subscription.DoesNotExist as exc:
            raise NotFoundServiceError("Subscription not found for tenant.") from exc
