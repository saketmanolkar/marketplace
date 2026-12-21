"""Validate customer commands and serialize cart summaries and purchase records."""

from rest_framework import serializers

from catalogue.serializers import ProductImageField
from config.api import RequestSerializer

from .models import Order, OrderItem


class PositiveIntegerField(serializers.IntegerField):
    """Reject booleans, fractional quantities and string coercion in JSON."""

    def to_internal_value(self, data):
        """Require an actual JSON integer before checking the database range."""
        if type(data) is not int:
            self.fail("invalid")
        return super().to_internal_value(data)


class QuantitySerializer(RequestSerializer):
    """PATCH replaces a quantity and cannot move an item to another cart or product."""

    quantity = PositiveIntegerField(min_value=1, max_value=2**31 - 1)


class AddItemSerializer(QuantitySerializer):
    """POST adds this many instruments to the existing quantity, if any."""

    product_id = PositiveIntegerField(min_value=1, max_value=2**63 - 1)


class CheckoutSerializer(RequestSerializer):
    """Only an optional cart revision may come from the customer."""

    expected_updated_at = serializers.DateTimeField(required=False)


class CartProductSerializer(serializers.Serializer):
    """Group the service's flat product fields without another product query."""

    id = serializers.IntegerField(source="product_id")
    name = serializers.CharField()
    listing_type = serializers.CharField()
    image = serializers.CharField(allow_null=True)


class CartLineSerializer(serializers.Serializer):
    """Keep stale items visible, including listings that no longer have a price."""

    id = serializers.IntegerField(source="cart_item_id")
    product = CartProductSerializer(source="*")
    quantity = serializers.IntegerField()
    unit_price = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True)
    subtotal = serializers.DecimalField(max_digits=None, decimal_places=2, allow_null=True)
    available_quantity = serializers.IntegerField(source="available_units")
    is_available = serializers.BooleanField()
    can_purchase = serializers.BooleanField(source="can_checkout")
    unavailability_reason = serializers.CharField(source="reason", allow_null=True)


class CartSerializer(serializers.Serializer):
    """Totals use today's prices and include priced lines even when unavailable."""

    id = serializers.IntegerField(source="cart_id")
    items = CartLineSerializer(many=True)
    total_quantity = serializers.IntegerField()
    total_amount = serializers.DecimalField(max_digits=None, decimal_places=2)
    can_checkout = serializers.BooleanField()
    updated_at = serializers.DateTimeField()


class OrderSerializer(serializers.ModelSerializer):
    """Public receipt fields shared by checkout, winner payment and order history."""

    class Meta:
        model = Order
        fields = ("id", "status", "payment_status", "total_amount", "created_at", "paid_at")
        read_only_fields = fields


class OrderSummarySerializer(OrderSerializer):
    """Use database aggregates for the count of physical instruments and sale types."""

    item_count = serializers.IntegerField()
    purchase_types = serializers.ListField(child=serializers.CharField())

    class Meta(OrderSerializer.Meta):
        fields = OrderSerializer.Meta.fields + ("item_count", "purchase_types")
        read_only_fields = fields


class PurchasedProductSerializer(serializers.Serializer):
    """Display current product metadata without suggesting today's price was paid."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    image = ProductImageField()


class OrderItemSerializer(serializers.ModelSerializer):
    """One historical price per instrument, with no internal inventory identifiers."""

    product = PurchasedProductSerializer(source="product_unit.product")

    class Meta:
        model = OrderItem
        fields = ("id", "product", "purchase_type", "purchase_price", "auction_id")
        read_only_fields = fields


class OrderDetailSerializer(OrderSerializer):
    """Present recorded order lines, including cancelled attempts."""

    items = OrderItemSerializer(many=True, read_only=True)

    class Meta(OrderSerializer.Meta):
        fields = OrderSerializer.Meta.fields + ("items",)
        read_only_fields = fields
