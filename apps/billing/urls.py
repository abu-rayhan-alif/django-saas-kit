from django.urls import path

from apps.billing.views import BillingPortalView, CheckoutSessionView, StripeWebhookView

urlpatterns = [
    path("webhook/", StripeWebhookView.as_view(), name="stripe-webhook"),
    path("checkout/", CheckoutSessionView.as_view(), name="billing-checkout"),
    path("portal/", BillingPortalView.as_view(), name="billing-portal"),
]
