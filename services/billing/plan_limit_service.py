"""Plan limit enforcement — checks tenant quotas before mutations."""

from __future__ import annotations

from typing import TYPE_CHECKING

import structlog

from services.exceptions import PlanLimitExceededError

if TYPE_CHECKING:
    from apps.billing.models import Plan
    from apps.tenants.models import Tenant

log = structlog.get_logger(__name__)


class PlanLimitService:
    """
    Stateless service for enforcing subscription plan limits.

    Call ``check_member_limit(tenant)`` before adding a new member to a
    tenant.  Raises ``PlanLimitExceededError`` if the quota is reached.

    Usage::

        PlanLimitService.check_member_limit(tenant)  # raises if over limit
    """

    @staticmethod
    def get_plan(tenant: Tenant) -> Plan | None:
        """Return the Plan associated with *tenant*'s subscription, or None."""
        try:
            sub = tenant.subscription
            return sub.plan
        except Exception:  # noqa: BLE001
            return None

    @staticmethod
    def get_member_count(tenant: Tenant) -> int:
        """Count current members (any role) in *tenant*."""
        from apps.rbac.models import UserTenantRole  # noqa: PLC0415

        return UserTenantRole.objects.filter(tenant=tenant).count()

    @staticmethod
    def check_member_limit(tenant: Tenant) -> None:
        """
        Raise ``PlanLimitExceededError`` if adding another member would
        exceed the tenant's plan quota.

        If the tenant has no plan, limits are not enforced (default free tier
        falls back to plan defaults defined on the ``Plan`` model).
        """
        plan = PlanLimitService.get_plan(tenant)
        if plan is None or plan.is_unlimited_members():
            return

        current = PlanLimitService.get_member_count(tenant)
        if current >= plan.max_members:
            log.warning(
                "plan_limit.members_exceeded",
                tenant_id=str(tenant.pk),
                current=current,
                max_members=plan.max_members,
                plan=plan.slug,
            )
            raise PlanLimitExceededError(
                f"Your plan allows up to {plan.max_members} member(s). "
                f"Upgrade your plan to add more members."
            )

    @staticmethod
    def get_storage_bytes_used(tenant: Tenant) -> int:
        """Sum avatar file sizes for all members of *tenant*."""
        from apps.users.models import UserProfile  # noqa: PLC0415

        total = 0
        profiles = (
            UserProfile.objects.filter(user__tenant_roles__tenant=tenant)
            .distinct()
            .only("avatar")
        )
        for profile in profiles:
            if not profile.avatar:
                continue
            try:
                total += profile.avatar.size
            except Exception:  # noqa: BLE001
                continue
        return total

    @staticmethod
    def check_storage_limit(tenant: Tenant, additional_bytes: int) -> None:
        """
        Raise ``PlanLimitExceededError`` if current usage plus *additional_bytes*
        would exceed the tenant plan storage quota (``max_storage_mb``).
        """
        if additional_bytes <= 0:
            return

        plan = PlanLimitService.get_plan(tenant)
        if plan is None or plan.is_unlimited_storage():
            return

        limit_bytes = plan.max_storage_mb * 1024 * 1024
        used = PlanLimitService.get_storage_bytes_used(tenant)
        if used + additional_bytes > limit_bytes:
            log.warning(
                "plan_limit.storage_exceeded",
                tenant_id=str(tenant.pk),
                used_bytes=used,
                additional_bytes=additional_bytes,
                max_storage_mb=plan.max_storage_mb,
                plan=plan.slug,
            )
            raise PlanLimitExceededError(
                f"Your plan allows up to {plan.max_storage_mb} MiB of storage. "
                f"Upgrade your plan to upload more files."
            )
