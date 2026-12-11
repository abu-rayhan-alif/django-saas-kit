"""Authentication models — TOTP two-factor authentication and API keys."""

from __future__ import annotations

import secrets
import uuid

from django.conf import settings
from django.db import models

from apps.authentication.crypto import decrypt_json, decrypt_value, encrypt_json, encrypt_value


def _generate_backup_codes() -> list[str]:
    """Return 8 single-use alphanumeric backup codes."""
    return [secrets.token_hex(5).upper() for _ in range(8)]


class UserTOTP(models.Model):
    """
    Stores TOTP 2FA state for a user.

    One row per user.  Created when the user initiates 2FA setup.
    ``is_enabled`` is set to True only after the user successfully verifies
    their first TOTP code (confirming the authenticator app is correctly
    configured).
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="totp",
    )
    secret = models.CharField(
        max_length=512,
        help_text="Base32 TOTP secret (Fernet-encrypted at rest when set via set_secret()).",
    )
    is_enabled = models.BooleanField(default=False)
    # Backup codes: list of plain-text codes.  Each is single-use.
    backup_codes = models.JSONField(default=_generate_backup_codes)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "User TOTP"
        verbose_name_plural = "User TOTPs"

    def __str__(self) -> str:
        status = "enabled" if self.is_enabled else "pending"
        return f"TOTP({self.user}, {status})"

    def get_secret(self) -> str:
        return decrypt_value(self.secret)

    def set_secret(self, plaintext: str) -> None:
        self.secret = encrypt_value(plaintext)

    def get_backup_codes(self) -> list[str]:
        return decrypt_json(self.backup_codes)

    def set_backup_codes(self, codes: list[str]) -> None:
        self.backup_codes = encrypt_json(codes)

    def use_backup_code(self, code: str) -> bool:
        """Consume a backup code.  Returns True if the code was valid and unused."""
        code = code.strip().upper()
        codes = self.get_backup_codes()
        if code in codes:
            self.set_backup_codes([c for c in codes if c != code])
            self.save(update_fields=["backup_codes", "updated_at"])
            return True
        return False


class ApiKey(models.Model):
    """Tenant-scoped API key for machine-to-machine access."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "tenants.Tenant",
        on_delete=models.CASCADE,
        related_name="api_keys",
    )
    name = models.CharField(max_length=128)
    key_prefix = models.CharField(max_length=16, db_index=True)
    key_hash = models.CharField(max_length=64, unique=True)
    scopes = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text="Optional space-separated scope labels.",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="api_keys_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name = "API key"
        verbose_name_plural = "API keys"
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"ApiKey({self.name}, {self.key_prefix}…)"
