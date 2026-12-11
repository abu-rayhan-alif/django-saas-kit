"""Tenant API serializers."""

from __future__ import annotations

from rest_framework import serializers

from apps.tenants.models import Domain, Tenant


class DomainSerializer(serializers.ModelSerializer):
    class Meta:
        model = Domain
        fields = ("id", "domain", "is_primary")
        read_only_fields = fields


class TenantSerializer(serializers.ModelSerializer):
    domains = DomainSerializer(many=True, read_only=True)

    class Meta:
        model = Tenant
        fields = (
            "id",
            "name",
            "slug",
            "schema_name",
            "is_active",
            "created_at",
            "updated_at",
            "domains",
        )
        read_only_fields = (
            "id",
            "slug",
            "schema_name",
            "created_at",
            "updated_at",
            "domains",
        )


class TenantCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=255)
    schema_name = serializers.SlugField(max_length=100)
    domain = serializers.CharField(max_length=253, required=False, allow_blank=True)

    def validate(self, attrs: dict) -> dict:
        schema_name = attrs["schema_name"].strip().lower()
        domain = (attrs.get("domain") or "").strip().lower()
        if not domain:
            domain = f"{schema_name}.localhost"
        attrs["schema_name"] = schema_name
        attrs["domain"] = domain
        return attrs


class TenantUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=255, required=False)
    is_active = serializers.BooleanField(required=False)

    def validate(self, attrs: dict) -> dict:
        if not attrs:
            raise serializers.ValidationError("Provide at least one field to update.")
        return attrs
