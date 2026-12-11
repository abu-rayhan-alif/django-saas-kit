"""REST views for tenant API keys."""

from __future__ import annotations

from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from services.auth import ApiKeyService
from services.exceptions import NotFoundServiceError, ValidationServiceError

from apps.authentication.serializers import ApiKeyCreateSerializer
from apps.rbac.permissions import HasRolePermission


def _serialize_key(api_key, *, include_secret: bool = False, plaintext: str | None = None):
    data = {
        "id": str(api_key.id),
        "name": api_key.name,
        "key_prefix": api_key.key_prefix,
        "scopes": api_key.scopes,
        "created_at": api_key.created_at.isoformat(),
        "last_used_at": api_key.last_used_at.isoformat() if api_key.last_used_at else None,
        "is_active": api_key.is_active,
    }
    if include_secret and plaintext:
        data["key"] = plaintext
    return data


class ApiKeyListCreateView(APIView):
    """GET/POST /api/v1/auth/api-keys/ — tenant-scoped; owner/admin only."""

    permission_classes = [IsAuthenticated, HasRolePermission]
    required_roles = ["owner", "admin"]

    @extend_schema(
        tags=["Auth / API Keys"],
        summary="List active API keys for the current tenant",
    )
    def get(self, request):
        tenant = getattr(request, "tenant", None)
        if tenant is None:
            return Response(
                {"detail": "Tenant context required."}, status=status.HTTP_400_BAD_REQUEST
            )
        keys = ApiKeyService.list_for_tenant(tenant)
        return Response([_serialize_key(k) for k in keys])

    @extend_schema(
        tags=["Auth / API Keys"],
        summary="Create a new API key (plaintext shown once)",
        request=ApiKeyCreateSerializer,
        responses={201: OpenApiResponse(description="API key created")},
    )
    def post(self, request):
        tenant = getattr(request, "tenant", None)
        if tenant is None:
            return Response(
                {"detail": "Tenant context required."}, status=status.HTTP_400_BAD_REQUEST
            )

        serializer = ApiKeyCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            result = ApiKeyService.create(
                tenant=tenant,
                name=serializer.validated_data["name"],
                created_by=request.user,
                scopes=serializer.validated_data.get("scopes", ""),
            )
        except ValidationServiceError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(
            _serialize_key(result.api_key, include_secret=True, plaintext=result.plaintext_key),
            status=status.HTTP_201_CREATED,
        )


class ApiKeyRevokeView(APIView):
    """POST /api/v1/auth/api-keys/<uuid>/revoke/"""

    permission_classes = [IsAuthenticated, HasRolePermission]
    required_roles = ["owner", "admin"]

    @extend_schema(
        tags=["Auth / API Keys"],
        summary="Revoke an API key",
        responses={204: None, 404: None},
    )
    def post(self, request, key_id):
        tenant = getattr(request, "tenant", None)
        if tenant is None:
            return Response(
                {"detail": "Tenant context required."}, status=status.HTTP_400_BAD_REQUEST
            )
        try:
            ApiKeyService.revoke(tenant, str(key_id))
        except NotFoundServiceError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_404_NOT_FOUND)
        return Response(status=status.HTTP_204_NO_CONTENT)