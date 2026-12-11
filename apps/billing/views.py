"""Stripe webhook + Checkout / Customer Portal endpoints."""

from __future__ import annotations

import structlog
from django.conf import settings
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView
from services.billing import BillingService
from services.exceptions import ValidationServiceError

from apps.billing.models import WebhookEvent
from apps.billing.serializers import (
    BillingPortalResponseSerializer,
    BillingPortalSerializer,
    CheckoutSessionResponseSerializer,
    CheckoutSessionSerializer,
)
from apps.billing.tasks import handle_stripe_event
from apps.rbac.permissions import HasRolePermission

log = structlog.get_logger(__name__)

# Events we handle — all others are acknowledged and ignored
HANDLED_EVENTS: frozenset[str] = frozenset(
    {
        "customer.subscription.created",
        "customer.subscription.updated",
        "customer.subscription.deleted",
        "invoice.payment_succeeded",
        "invoice.payment_failed",
        "customer.subscription.trial_will_end",
    }
)


@method_decorator(csrf_exempt, name="dispatch")
class StripeWebhookView(APIView):
    """
    POST /api/v1/billing/webhook/

    Validates the Stripe-Signature header, deduplicates events, and dispatches
    processing to a Celery task so the webhook response is always fast.
    """

    authentication_classes = []
    permission_classes = []

    def post(self, request: Request) -> Response:
        import stripe  # imported lazily — only needed if billing is active

        payload = request.body
        sig_header = request.META.get("HTTP_STRIPE_SIGNATURE", "")
        webhook_secret = getattr(settings, "STRIPE_WEBHOOK_SECRET", "")

        if not webhook_secret:
            log.error("billing.webhook_secret_missing")
            return Response(
                {"error": "misconfigured"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

        try:
            event = stripe.Webhook.construct_event(  # type: ignore[no-untyped-call]
                payload, sig_header, webhook_secret
            )
        except ValueError:
            log.warning("billing.webhook_invalid_payload")
            return Response({"error": "invalid_payload"}, status=status.HTTP_400_BAD_REQUEST)
        except stripe.SignatureVerificationError:
            log.warning("billing.webhook_invalid_signature")
            return Response({"error": "invalid_signature"}, status=status.HTTP_400_BAD_REQUEST)

        event_id: str = event["id"]
        event_type: str = event["type"]

        if event_type not in HANDLED_EVENTS:
            return Response({"status": "ignored", "type": event_type})

        # Idempotency guard — duplicate delivery is normal for Stripe.
        # get_or_create is atomic: concurrent deliveries can't both insert.
        _, created = WebhookEvent.objects.get_or_create(
            stripe_event_id=event_id,
            defaults={"event_type": event_type, "payload": event["data"]},
        )
        if not created:
            log.info("billing.webhook_duplicate", event_id=event_id)
            return Response({"status": "duplicate"})

        handle_stripe_event.delay(event_id, event_type, dict(event["data"]))
        log.info("billing.webhook_queued", event_id=event_id, event_type=event_type)
        return Response({"status": "queued"})


class CheckoutSessionView(APIView):
    """POST /api/v1/billing/checkout/ — create a Stripe Checkout Session."""

    permission_classes = [IsAuthenticated, HasRolePermission]
    required_roles = ["owner", "admin"]

    @extend_schema(
        tags=["Billing"],
        summary="Create a Stripe Checkout session",
        request=CheckoutSessionSerializer,
        responses={
            200: CheckoutSessionResponseSerializer,
            400: OpenApiResponse(description="Validation error"),
        },
    )
    def post(self, request: Request) -> Response:
        tenant = getattr(request, "tenant", None)
        if tenant is None:
            return Response(
                {"error": "validation_error", "message": "Tenant context required.", "details": {}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = CheckoutSessionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        try:
            result = BillingService.create_checkout_session(
                tenant,
                price_id=data["price_id"],
                success_url=data.get("success_url") or "",
                cancel_url=data.get("cancel_url") or "",
                customer_email=getattr(request.user, "email", "") or "",
            )
        except ValidationServiceError as exc:
            return Response(
                {"error": "validation_error", "message": str(exc), "details": {}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(result)


class BillingPortalView(APIView):
    """POST /api/v1/billing/portal/ — create a Stripe Customer Portal session."""

    permission_classes = [IsAuthenticated, HasRolePermission]
    required_roles = ["owner", "admin"]

    @extend_schema(
        tags=["Billing"],
        summary="Create a Stripe Customer Portal session",
        request=BillingPortalSerializer,
        responses={
            200: BillingPortalResponseSerializer,
            400: OpenApiResponse(description="Validation error"),
        },
    )
    def post(self, request: Request) -> Response:
        tenant = getattr(request, "tenant", None)
        if tenant is None:
            return Response(
                {"error": "validation_error", "message": "Tenant context required.", "details": {}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = BillingPortalSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            result = BillingService.create_billing_portal_session(
                tenant,
                return_url=serializer.validated_data.get("return_url") or "",
                customer_email=getattr(request.user, "email", "") or "",
            )
        except ValidationServiceError as exc:
            return Response(
                {"error": "validation_error", "message": str(exc), "details": {}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(result)
