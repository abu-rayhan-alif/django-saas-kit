"""DRF authentication backends."""

from __future__ import annotations

from rest_framework import authentication
from rest_framework.request import Request
from services.auth.api_key_service import ApiKeyService


class ApiKeyAuthentication(authentication.BaseAuthentication):
    """
    Authenticate via ``Authorization: Api-Key <key>`` or ``X-Api-Key`` header.

    On success sets ``request.tenant`` from the key's tenant.
    """

    keyword = "Api-Key"

    def authenticate(self, request: Request):
        raw_key = self._extract_key(request)
        if not raw_key:
            return None

        result = ApiKeyService.authenticate(raw_key)
        if result is None:
            return None

        user, tenant = result
        request.tenant = tenant  # type: ignore[attr-defined]
        return (user, None)

    @staticmethod
    def _extract_key(request: Request) -> str | None:
        header = request.headers.get("Authorization", "")
        if header.startswith(f"{ApiKeyAuthentication.keyword} "):
            return header[len(ApiKeyAuthentication.keyword) + 1 :].strip()

        alt = request.headers.get("X-Api-Key")
        if alt:
            return alt.strip()
        return None