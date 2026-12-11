"""Tenant HTTP views — thin adapters over TenantService."""

from __future__ import annotations

from typing import cast

from django.contrib.auth.models import AbstractBaseUser
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView
from services.exceptions import ConflictServiceError, NotFoundServiceError, ValidationServiceError
from services.rbac import RBACService
from services.tenants import TenantService

from apps.rbac.models import RoleChoices
from apps.tenants.serializers import (
    TenantCreateSerializer,
    TenantSerializer,
    TenantUpdateSerializer,
)


class TenantListCreateView(APIView):
    """
    GET  /api/v1/tenants/  — list tenants the caller belongs to
    POST /api/v1/tenants/  — create a tenant and become its owner
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Tenants"],
        summary="List tenants for the current user",
        responses={200: TenantSerializer(many=True)},
    )
    def get(self, request: Request) -> Response:
        tenants = TenantService.list_for_user(cast(AbstractBaseUser, request.user))
        return Response(TenantSerializer(tenants, many=True).data)

    @extend_schema(
        tags=["Tenants"],
        summary="Create a new tenant",
        request=TenantCreateSerializer,
        responses={
            201: TenantSerializer,
            400: OpenApiResponse(description="Validation error"),
            409: OpenApiResponse(description="Slug or domain already taken"),
        },
    )
    def post(self, request: Request) -> Response:
        serializer = TenantCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        try:
            result = TenantService.provision_for_user(
                cast(AbstractBaseUser, request.user),
                name=data["name"],
                schema_name=data["schema_name"],
                domain=data["domain"],
            )
        except ValidationServiceError as exc:
            return Response(
                {"error": "validation_error", "message": str(exc), "details": {}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except ConflictServiceError as exc:
            return Response(
                {"error": "conflict", "message": str(exc), "details": {}},
                status=status.HTTP_409_CONFLICT,
            )

        return Response(
            TenantSerializer(result.tenant).data,
            status=status.HTTP_201_CREATED,
        )


class TenantDetailView(APIView):
    """
    GET   /api/v1/tenants/<tenant_id>/  — retrieve (member+)
    PATCH /api/v1/tenants/<tenant_id>/  — update (owner/admin)
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Tenants"],
        summary="Retrieve a tenant the current user belongs to",
        responses={200: TenantSerializer, 404: OpenApiResponse(description="Not found")},
    )
    def get(self, request: Request, tenant_id: str) -> Response:
        try:
            tenant = TenantService.get_for_user(
                cast(AbstractBaseUser, request.user), tenant_id
            )
        except NotFoundServiceError as exc:
            return Response(
                {"error": "not_found", "message": str(exc), "details": {}},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(TenantSerializer(tenant).data)

    @extend_schema(
        tags=["Tenants"],
        summary="Update a tenant (owner/admin)",
        request=TenantUpdateSerializer,
        responses={
            200: TenantSerializer,
            400: OpenApiResponse(description="Validation error"),
            403: OpenApiResponse(description="Forbidden"),
            404: OpenApiResponse(description="Not found"),
        },
    )
    def patch(self, request: Request, tenant_id: str) -> Response:
        try:
            tenant = TenantService.get_for_user(
                cast(AbstractBaseUser, request.user), tenant_id
            )
        except NotFoundServiceError as exc:
            return Response(
                {"error": "not_found", "message": str(exc), "details": {}},
                status=status.HTTP_404_NOT_FOUND,
            )

        if not RBACService.has_role(
            cast(AbstractBaseUser, request.user),
            tenant,
            [RoleChoices.OWNER, RoleChoices.ADMIN],
        ):
            return Response(
                {
                    "error": "permission_denied",
                    "message": "You do not have the required role to perform this action.",
                    "details": {},
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = TenantUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            tenant = TenantService.update_tenant(tenant, **serializer.validated_data)
        except ValidationServiceError as exc:
            return Response(
                {"error": "validation_error", "message": str(exc), "details": {}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(TenantSerializer(tenant).data)
