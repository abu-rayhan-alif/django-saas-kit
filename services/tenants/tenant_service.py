"""Tenant use-cases — no HTTP dependencies."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from django.db import transaction

from services.exceptions import (
    ConflictServiceError,
    NotFoundServiceError,
    ValidationServiceError,
)

if TYPE_CHECKING:
    from django.contrib.auth.models import AbstractBaseUser

    from apps.tenants.models import Tenant

_SLUG_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


@dataclass(frozen=True)
class CreateTenantResult:
    tenant: object
    domain: object


class TenantService:
    @staticmethod
    def normalize_slug(slug: str) -> str:
        """Lowercase, strip whitespace, replace spaces with hyphens."""
        normalized = slug.strip().lower().replace(" ", "-")
        if not normalized:
            raise ValidationServiceError("Tenant slug cannot be empty.")
        return normalized

    @staticmethod
    def validate_slug(slug: str) -> str:
        normalized = TenantService.normalize_slug(slug)
        if not _SLUG_PATTERN.match(normalized):
            raise ValidationServiceError(
                "Slug may only contain lowercase letters, numbers, and hyphens."
            )
        return normalized

    @staticmethod
    def create_tenant(
        name: str,
        schema_name: str,
        domain: str,
        *,
        is_primary: bool = True,
    ) -> CreateTenantResult:
        """
        Create a Tenant and its primary Domain atomically.

        Parameters
        ----------
        name:        Human-readable display name (e.g. "Acme Corp").
        schema_name: URL-safe identifier used for subdomain routing
                     (e.g. "acme" → ``acme.localhost``).  Also used as
                     the ``slug`` for API paths.
        domain:      Full hostname string to register (e.g. "acme.localhost").
        is_primary:  Mark this Domain as the primary entry point.

        Raises
        ------
        ValidationServiceError  — invalid schema_name format.
        ConflictServiceError    — schema_name or domain already taken.
        """
        from apps.tenants.models import Domain, Tenant  # noqa: PLC0415

        schema_name = TenantService.validate_slug(schema_name)
        domain = domain.strip().lower()

        if not domain:
            raise ValidationServiceError("Domain cannot be empty.")

        if Tenant.objects.filter(schema_name=schema_name).exists():
            raise ConflictServiceError(f"schema_name '{schema_name}' is already taken.")
        if Domain.objects.filter(domain=domain).exists():
            raise ConflictServiceError(f"Domain '{domain}' is already registered.")

        with transaction.atomic():
            tenant = Tenant.objects.create(
                name=name.strip(),
                slug=schema_name,
                schema_name=schema_name,
            )
            domain_obj = Domain.objects.create(
                tenant=tenant,
                domain=domain,
                is_primary=is_primary,
            )

        from apps.tenants.middleware import TenantMiddleware  # noqa: PLC0415

        TenantMiddleware.invalidate_cache(domain)
        return CreateTenantResult(tenant=tenant, domain=domain_obj)

    @staticmethod
    def provision_for_user(
        user: AbstractBaseUser,
        *,
        name: str,
        schema_name: str,
        domain: str,
    ) -> CreateTenantResult:
        """
        Create a tenant, assign *user* as owner, and attach a free-tier subscription.
        """
        from apps.rbac.models import RoleChoices  # noqa: PLC0415
        from services.rbac import RBACService  # noqa: PLC0415

        with transaction.atomic():
            result = TenantService.create_tenant(name, schema_name, domain)
            RBACService.assign_role(
                user,
                result.tenant,  # type: ignore[arg-type]
                RoleChoices.OWNER,
                assigned_by=user,
            )
            TenantService.ensure_free_subscription(result.tenant)  # type: ignore[arg-type]
        return result

    @staticmethod
    def ensure_free_subscription(tenant: Tenant) -> Any:
        """Create a trialing free subscription if the tenant has none."""
        from apps.billing.models import Plan, Subscription  # noqa: PLC0415

        existing = Subscription.objects.filter(tenant=tenant).first()
        if existing is not None:
            return existing

        plan, _ = Plan.objects.get_or_create(
            slug="free",
            defaults={
                "name": "Free",
                "max_members": 5,
                "max_storage_mb": 1024,
                "is_active": True,
            },
        )
        return Subscription.objects.create(
            tenant=tenant,
            plan=plan,
            stripe_customer_id=f"pending_{tenant.pk}",
            status=Subscription.Status.TRIALING,
        )

    @staticmethod
    def list_for_user(user: AbstractBaseUser) -> list[Tenant]:
        """Return tenants where *user* has any role."""
        from apps.rbac.models import UserTenantRole  # noqa: PLC0415

        return list(
            tenant
            for tenant in (
                role.tenant
                for role in UserTenantRole.objects.filter(user_id=user.pk).select_related(
                    "tenant"
                )
            )
        )

    @staticmethod
    def get_for_user(user: AbstractBaseUser, tenant_id: str) -> Tenant:
        """Return a tenant the user belongs to, or raise NotFoundServiceError."""
        from apps.rbac.models import UserTenantRole  # noqa: PLC0415
        from apps.tenants.models import Tenant  # noqa: PLC0415

        try:
            tenant = Tenant.objects.get(pk=tenant_id)
        except (Tenant.DoesNotExist, ValueError) as exc:
            raise NotFoundServiceError("Tenant not found.") from exc

        if not UserTenantRole.objects.filter(user_id=user.pk, tenant=tenant).exists():
            raise NotFoundServiceError("Tenant not found.")
        return tenant

    @staticmethod
    def update_tenant(
        tenant: Tenant,
        *,
        name: str | None = None,
        is_active: bool | None = None,
    ) -> Tenant:
        """Update mutable tenant fields."""
        update_fields: list[str] = ["updated_at"]
        if name is not None:
            name = name.strip()
            if not name:
                raise ValidationServiceError("Tenant name cannot be empty.")
            tenant.name = name
            update_fields.append("name")
        if is_active is not None:
            tenant.is_active = is_active
            update_fields.append("is_active")
        tenant.save(update_fields=update_fields)
        return tenant
