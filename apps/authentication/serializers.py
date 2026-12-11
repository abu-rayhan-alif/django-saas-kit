from django.contrib.auth import get_user_model
from rest_framework import serializers

User = get_user_model()


class RegisterSerializer(serializers.Serializer):
    email = serializers.EmailField()
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(write_only=True, min_length=8)
    first_name = serializers.CharField(max_length=150, required=False, default="")
    last_name = serializers.CharField(max_length=150, required=False, default="")


class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField(help_text="Email address associated with the account.")


class EmailVerificationConfirmSerializer(serializers.Serializer):
    uid = serializers.CharField(help_text="Base64-encoded user ID from the verification email.")
    token = serializers.CharField(help_text="Signed verification token from the email.")


class ApiKeyCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=128)
    scopes = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class PasswordResetConfirmSerializer(serializers.Serializer):
    uid = serializers.CharField(help_text="Base64-encoded user ID from the reset email.")
    token = serializers.CharField(help_text="Password-reset token from the reset email.")
    new_password = serializers.CharField(
        write_only=True,
        min_length=8,
        help_text="New password (min 8 characters).",
    )
