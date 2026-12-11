"""Tenant API key lifecycle — create, revoke, authenticate."""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from typing import TYPE_CHECKING

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from services.exceptions import NotFoundServiceError, ValidationServiceError

if TYPE_CHECKING:
    from apps.authentication.models import ApiKey
    from apps.tenants.models import Tenant

User = get_user_model()


@dataclass(frozen=True)
class ApiKeyCreateResult:
    api_key: ApiKey
    plaintext_key: str


class ApiKeyService:
    @staticmethod
    def _hash_key(plaintext: str) -> str:
        return hashlib.sha256(plaintext.encode("utf-8")).hexdigest()

    @staticmethod
    def create(
        tenant: Tenant,
        name: str,
        created_by,
        scopes: str = "",
    ) -> ApiKeyCreateResult:
        from apps.authentication.models import ApiKey  # noqa: PLC0415

        name = name.strip()
        if not name:
            raise ValidationServiceError("API key name is required.")

        plaintext = secrets.token_urlsafe(32)
        prefix = plaintext[:8]
        key_hash = ApiKeyService._hash_key(plaintext)

        api_key = ApiKey.objects.create(
            tenant=tenant,
            name=name,
            key_prefix=prefix,
            key_hash=key_hash,
            scopes=scopes.strip(),
            created_by=created_by,
        )
        return ApiKeyCreateResult(api_key=api_key, plaintext_key=plaintext)

    @staticmethod
    def list_for_tenant(tenant: Tenant):
        from apps.authentication.models import ApiKey  # noqa: PLC0415

        return ApiKey.objects.filter(tenant=tenant, is_active=True)

    @staticmethod
    def revoke(tenant: Tenant, key_id: str) -> None:
        from apps.authentication.models import ApiKey  # noqa: PLC0415

        try:
            api_key = ApiKey.objects.get(pk=key_id, tenant=tenant)
        except ApiKey.DoesNotExist as exc:
            raise NotFoundServiceError("API key not found.") from exc

        if not api_key.is_active:
            return

        api_key.is_active = False
        api_key.save(update_fields=["is_active"])

    @staticmethod
    def authenticate(plaintext_key: str):
        """Return (user, tenant) for a valid key, or ``None``."""
        from apps.authentication.models import ApiKey  # noqa: PLC0415

        if not plaintext_key or len(plaintext_key) < 16:
            return None

        key_hash = ApiKeyService._hash_key(plaintext_key)
        try:
            api_key = ApiKey.objects.select_related("tenant", "created_by").get(
                key_hash=key_hash,
                is_active=True,
            )
        except ApiKey.DoesNotExist:
            return None

        if api_key.created_by_id is None or not api_key.created_by.is_active:
            return None

        with transaction.atomic():
            ApiKey.objects.filter(pk=api_key.pk).update(last_used_at=timezone.now())

        return api_key.created_by, api_key.tenant