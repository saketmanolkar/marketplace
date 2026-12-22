"""Customer-only cart, payment and order endpoints using the existing services."""

from django.conf import settings
from django.contrib.postgres.aggregates import ArrayAgg
from django.db.models import Count, Prefetch, Q
from django.shortcuts import get_object_or_404
from rest_framework.response import Response

from auctions.models import Auction
from config.api import CustomerAPIView

from . import services
from .models import OrderItem, PaymentStatus
from .serializers import (
    AddItemSerializer, CartSerializer, CheckoutSerializer, OrderDetailSerializer,
    OrderSerializer, OrderSummarySerializer, QuantitySerializer,
)


def cart_response(user, status=200):
    """Return the same current summary after a mutation as a fresh cart GET."""
    return Response(CartSerializer(services.get_cart_summary(user=user)).data, status=status)


class CartView(CustomerAPIView):
    """Read or empty the reusable cart owned by this session."""

    def get(self, request):
        """The service creates an empty cart on the customer's first visit."""
        return cart_response(request.user)

    def delete(self, request):
        """Clear only the current customer's lines, preserving the cart."""
        services.clear_cart(user=request.user)
        return Response(status=204)


class AddCartItemView(CustomerAPIView):
    """Let the service combine repeated products and validate current availability."""

    serializer_class = AddItemSerializer

    def post(self, request):
        """Adding to the cart never reserves a physical unit."""
        services.add_to_cart(user=request.user, **self.validated_input())
        return cart_response(request.user, status=201)


class CartItemView(CustomerAPIView):
    """Both services look up the line inside the customer's own locked cart."""

    serializer_class = QuantitySerializer

    def patch(self, request, pk):
        """Revalidate availability for the requested replacement quantity."""
        services.update_cart_item(
            user=request.user, cart_item_id=pk, **self.validated_input(),
        )
        return cart_response(request.user)

    def delete(self, request, pk):
        """Allow removal even if the listing has expired or sold out."""
        services.remove_from_cart(user=request.user, cart_item_id=pk)
        return Response(status=204)


def mock_outcome():
    """Default to a successful local payment. Only server-side tests override this."""
    return getattr(settings, "MOCK_PAYMENT_OUTCOME", "SUCCESS")


def payment_response(order, message, auction=None):
    """A declined payment commits a cancelled order and must return a non-2xx status."""
    body = {"order": OrderSerializer(order).data}
    if auction is not None:
        body["auction"] = auction
    if order.payment_status == PaymentStatus.FAILED:
        body.update(code="payment_failed", detail="Payment failed. You can try again.")
        return Response(body, status=402)
    body["message"] = message
    return Response(body, status=201)


class CheckoutView(CustomerAPIView):
    """Submit the entire server-side cart, including any eligible Buy Now line."""

    serializer_class = CheckoutSerializer

    def post(self, request):
        """Stock, pricing, payment and cart clearing belong to the atomic service."""
        order = services.checkout_cart(
            user=request.user, outcome=mock_outcome(), **self.validated_input(),
        )
        return payment_response(order, "Checkout completed successfully.")


class WinnerPaymentView(CustomerAPIView):
    """Pay the reserved winning amount directly, independently of the cart."""

    def post(self, request, pk):
        """Reject all client payment fields before the service locks and checks the win."""
        self.validated_input()
        order = services.pay_for_won_auction(user=request.user, auction_id=pk, outcome=mock_outcome())
        auction = Auction.objects.values("id", "status").get(pk=pk)
        return payment_response(order, "Auction payment completed successfully.", auction)


class OrderListView(CustomerAPIView):
    """Include cancelled attempts alongside confirmed purchases, newest first."""

    serializer_class = OrderSummarySerializer

    def get(self, request):
        """Group physical lines in PostgreSQL without retrieving each line or product."""
        orders = request.user.orders.annotate(
            item_count=Count("items"),
            purchase_types=ArrayAgg(
                "items__purchase_type", distinct=True, order_by="items__purchase_type",
                filter=Q(items__isnull=False), default=[],
            ),
        ).order_by("-created_at", "-pk")
        page = self.paginate_queryset(orders)
        return self.get_paginated_response(self.get_serializer(page, many=True).data)


class OrderDetailView(CustomerAPIView):
    """A foreign order and a missing order are indistinguishable to the caller."""

    serializer_class = OrderDetailSerializer

    def get(self, request, pk):
        """Fetch all related instruments together without exposing their unit IDs."""
        lines = OrderItem.objects.select_related("product_unit__product").only(
            "order_id", "purchase_price", "purchase_type", "auction_id",
            "product_unit__product__name", "product_unit__product__image",
        ).order_by("pk")
        orders = request.user.orders.prefetch_related(Prefetch("items", queryset=lines))
        order = get_object_or_404(orders, pk=pk)
        return Response(self.get_serializer(order).data)
