"""Shared HTTP policy for shopping and auction endpoints only."""

import logging

from django.core.exceptions import PermissionDenied, ValidationError as ServiceError
from django.http import Http404
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import exceptions, serializers
from rest_framework.generics import GenericAPIView
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response

logger = logging.getLogger(__name__)


class CustomerPermission(BasePermission):
    """Apply the store's customer restrictions to reads as well as writes."""

    def has_permission(self, request, view):
        """Services recheck the account after waiting for locks on writes."""
        user = request.user
        return user.is_active and not (user.is_staff or user.is_superuser)


class RequestSerializer(serializers.Serializer):
    """Accept only declared JSON fields, including on endpoints with no inputs."""

    def to_internal_value(self, data):
        """Reject extra keys instead of silently ignoring forged ownership or prices."""
        if not isinstance(data, dict) or data.keys() - self.fields.keys():
            raise serializers.ValidationError({
                "non_field_errors": ["Expected a JSON object with only supported fields."],
            })
        return super().to_internal_value(data)


class HistoryPagination(PageNumberPagination):
    """Bound the size of bid, order and win history pages."""

    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 50


# Allowlist public messages. Model validation can include private field names,
# constraint details or submitted values, so never forward exception text.
SERVICE_ERRORS = {
    "product_not_found": (404, "Product not found."),
    "item_not_found": (404, "Cart item not found."),
    "auction_not_found": (404, "Auction not found."),
    "not_winner": (403, "Only the auction winner can pay."),
    "invalid_amount": (400, "Enter a valid positive monetary amount."),
    "invalid_quantity": (400, "Enter a positive whole quantity."),
    "buy_now_quantity": (400, "Buy Now allows one instrument."),
    "auction_only": (409, "This product only accepts bids."),
    "buy_now_unavailable": (409, "Buy Now is unavailable."),
    "insufficient_stock": (409, "The requested quantity is no longer available."),
    "cart_changed": (409, "Your cart has changed. Review it again."),
    "empty_cart": (409, "Your cart is empty."),
    "not_awaiting_payment": (409, "This auction is not awaiting payment."),
    "unit_sold": (409, "This instrument has been sold."),
    "auction_not_active": (409, "This auction is not active."),
    "invalid_listing_type": (409, "This listing does not accept bids."),
    "auction_not_started": (409, "This auction has not started."),
    "auction_expired": (409, "This auction has ended."),
    "inconsistent_price": (409, "Bidding is temporarily unavailable."),
    "below_starting_price": (409, "Bid at least the starting price."),
    "below_minimum_bid": (409, "The bid is below the current minimum."),
}
ACCOUNT_ERRORS = {
    "authentication_required", "invalid_customer", "inactive_customer", "admin_customer",
    "invalid_bidder", "inactive_bidder", "admin_bidder",
}


def service_error_response(error):
    """Translate expected failures after the service's atomic block has exited."""
    code = getattr(error, "code", None)
    if code in ACCOUNT_ERRORS:
        return Response({"code": "forbidden", "detail": "A customer account is required."}, 403)
    if code not in SERVICE_ERRORS:
        # Model validation (for example, a total outside the order's precision).
        return Response({"code": "invalid_state", "detail": "This operation is unavailable."}, 409)
    status, detail = SERVICE_ERRORS[code]
    data = {"code": code, "detail": detail}
    if code in ("below_starting_price", "below_minimum_bid"):
        data["minimum_next_bid"] = format(error.params["minimum"], ".2f")
    return Response(data, status)


@method_decorator(never_cache, name="dispatch")
class CustomerAPIView(GenericAPIView):
    """Use the project's session authentication and CSRF checks, with private defaults."""

    permission_classes = [IsAuthenticated, CustomerPermission]
    pagination_class = HistoryPagination
    serializer_class = RequestSerializer

    def validated_input(self):
        """Validate the request separately from the public response representation."""
        serializer = self.get_serializer(data=self.request.data)
        serializer.is_valid(raise_exception=True)
        return serializer.validated_data

    def handle_exception(self, exc):
        """Keep DRF's status and headers while providing a predictable JSON envelope."""
        if isinstance(exc, ServiceError):
            return service_error_response(exc)
        if not isinstance(exc, (exceptions.APIException, Http404, PermissionDenied)):
            # The service has already rolled back. Log the traceback server-side
            # and keep Django's DEBUG error page out of the customer response.
            logger.exception("Unhandled customer API failure")
            return Response({"code": "server_error", "detail": "Unable to process request."}, 500)
        response = super().handle_exception(exc)
        if isinstance(exc, exceptions.ValidationError):
            response.data = {
                "code": "invalid_request", "detail": "Check the submitted fields.",
                "errors": exc.detail,
            }
        else:
            code, detail = {
                400: ("invalid_request", "Invalid request body."),
                403: ("forbidden", "Check your customer session and CSRF token."),
                404: ("not_found", "Resource or page not found."),
                405: ("method_not_allowed", "Method not allowed."),
                406: ("not_acceptable", "Only JSON responses are available."),
                415: ("unsupported_media_type", "Send a JSON request."),
            }.get(response.status_code, ("request_failed", "Request failed."))
            response.data = {"code": code, "detail": detail}
        return response
