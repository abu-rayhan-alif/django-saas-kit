"""Billing API serializers."""

from __future__ import annotations

from rest_framework import serializers


class CheckoutSessionSerializer(serializers.Serializer):
    price_id = serializers.CharField(max_length=255)
    success_url = serializers.URLField(required=False, allow_blank=True)
    cancel_url = serializers.URLField(required=False, allow_blank=True)


class BillingPortalSerializer(serializers.Serializer):
    return_url = serializers.URLField(required=False, allow_blank=True)


class CheckoutSessionResponseSerializer(serializers.Serializer):
    checkout_url = serializers.URLField()
    session_id = serializers.CharField()


class BillingPortalResponseSerializer(serializers.Serializer):
    portal_url = serializers.URLField()
