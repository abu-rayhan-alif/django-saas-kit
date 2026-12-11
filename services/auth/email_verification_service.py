"""Email verification use-cases — Django TimestampSigner tokens."""

from __future__ import annotations

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.signing import BadSignature, SignatureExpired, TimestampSigner
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode

from services.exceptions import ValidationServiceError

User = get_user_model()
_SIGNER_SALT = "email-verification"


class EmailVerificationService:
    """Send and confirm signed email-verification links."""

    @staticmethod
    def _signer() -> TimestampSigner:
        return TimestampSigner(salt=_SIGNER_SALT)

    @staticmethod
    def _make_uid(user) -> str:
        return urlsafe_base64_encode(force_bytes(user.pk))

    @staticmethod
    def _user_from_uid(uid: str):
        try:
            pk = force_str(urlsafe_base64_decode(uid))
            return User.objects.get(pk=pk)
        except (TypeError, ValueError, OverflowError, User.DoesNotExist) as exc:
            raise ValidationServiceError("Invalid or malformed verification link.") from exc

    @staticmethod
    def make_token(user) -> str:
        uid = EmailVerificationService._make_uid(user)
        return EmailVerificationService._signer().sign(uid)

    @staticmethod
    def send_verification(user) -> None:
        """Queue a verification email for *user* (no-op if already verified)."""
        from apps.users.models import UserProfile  # noqa: PLC0415

        profile, _ = UserProfile.objects.get_or_create(user=user)
        if profile.email_verified:
            return

        uid = EmailVerificationService._make_uid(user)
        token = EmailVerificationService.make_token(user)
        frontend_url = getattr(settings, "FRONTEND_URL", "").rstrip("/")
        verify_link = f"{frontend_url}/verify-email/?uid={uid}&token={token}"
        hours_valid = settings.EMAIL_VERIFICATION_TIMEOUT // 3600

        from apps.authentication.tasks import send_email_verification_email  # noqa: PLC0415

        send_email_verification_email.delay(
            recipient_email=user.email,
            user_name=user.get_full_name() or user.username,
            verify_link=verify_link,
            uid=uid,
            token=token,
            hours_valid=hours_valid,
        )

    @staticmethod
    def confirm(uid: str, token: str) -> None:
        """Validate *uid* + *token* and mark the user's email as verified."""
        from apps.users.models import UserProfile  # noqa: PLC0415

        user = EmailVerificationService._user_from_uid(uid)
        expected_uid = EmailVerificationService._make_uid(user)
        if uid != expected_uid:
            raise ValidationServiceError("Invalid verification link.")

        try:
            signed_uid = EmailVerificationService._signer().unsign(
                token,
                max_age=settings.EMAIL_VERIFICATION_TIMEOUT,
            )
        except SignatureExpired as exc:
            raise ValidationServiceError(
                "This verification link has expired. Request a new one."
            ) from exc
        except BadSignature as exc:
            raise ValidationServiceError("Invalid verification link.") from exc

        if signed_uid != expected_uid:
            raise ValidationServiceError("Invalid verification link.")

        profile, _ = UserProfile.objects.get_or_create(user=user)
        if not profile.email_verified:
            profile.email_verified = True
            profile.save(update_fields=["email_verified"])