"""Block API access when the current tenant's subscription is not in good standing."""

from __future__ import annotations

from collections.abc import Callable

from django.http import HttpRequest, HttpResponse, JsonResponse

_ALLOWLIST_PREFIXES: tuple[str, ...] = (
    "/admin/",
    "/health/",
    "/ready/",
    "/metrics/",
    "/api/schema/",
    "/api/docs/",
    "/api/redoc/",
    "/static/",
    "/api/v1/auth/",
    "/api/v1/billing/webhook/",
    "/api/v1/billing/checkout/",
    "/api/v1/billing/portal/",
)


class SubscriptionAccessMiddleware:
    """
    After tenant resolution, deny product API access when
    ``subscription.is_access_allowed()`` is False.

    Billing recovery paths (checkout / portal / webhook) and auth remain open.
    """

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if any(request.path.startswith(p) for p in _ALLOWLIST_PREFIXES):
            return self.get_response(request)

        tenant = getattr(request, "tenant", None)
        if tenant is None:
            return self.get_response(request)

        # OneToOne may raise RelatedObjectDoesNotExist — treat as no gate
        try:
            sub = tenant.subscription  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            return self.get_response(request)

        if sub.is_access_allowed():
            return self.get_response(request)

        return JsonResponse(
            {
                "error": "subscription_inactive",
                "message": (
                    "Your subscription is inactive or past due. "
                    "Update billing to restore access."
                ),
                "details": {"status": sub.status},
            },
            status=402,
        )
