"""Thin Stripe SDK wrapper — isolated for mocking in tests."""

from __future__ import annotations

from typing import Any

from django.conf import settings

from services.exceptions import ValidationServiceError


def get_stripe() -> Any:
    """Return the configured stripe module, or raise if not configured."""
    secret = getattr(settings, "STRIPE_SECRET_KEY", "") or ""
    if not secret:
        raise ValidationServiceError("Stripe is not configured (STRIPE_SECRET_KEY missing).")
    import stripe

    stripe.api_key = secret
    return stripe
