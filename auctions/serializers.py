"""Public auction data, masked history and the signed-in customer's wins."""

from decimal import Decimal

from django.utils.crypto import salted_hmac
from rest_framework import serializers

from catalogue.models import ListingType
from catalogue.serializers import AuctionDetailSerializer, ProductImageField
from config.api import RequestSerializer

from .models import Auction, AuctionStatus, Bid
from .services import minimum_bid_amount


class BidAmountField(serializers.DecimalField):
    """Keep decimal input exact and reject JSON floats before DRF coerces them."""

    def to_internal_value(self, data):
        """Match the service's integer or decimal string input without rounding."""
        if type(data) not in (int, str) or "_" in str(data):
            raise serializers.ValidationError("Send the amount as a decimal string.")
        return super().to_internal_value(data)


class PlaceBidSerializer(RequestSerializer):
    """The session and URL supply the bidder and auction. Only the amount is writable."""

    amount = BidAmountField(max_digits=12, decimal_places=2, min_value=Decimal("0.01"))


class AuctionStateSerializer(AuctionDetailSerializer):
    """Extend the catalogue's public terms with live bidding data."""

    product_id = serializers.IntegerField(source="product_unit.product_id")
    listing_type = serializers.CharField(source="product_unit.product.listing_type")
    current_bid = serializers.DecimalField(
        source="highest_bid", max_digits=12, decimal_places=2, allow_null=True,
    )
    minimum_next_bid = serializers.SerializerMethodField()
    buy_now_price = serializers.SerializerMethodField()
    bid_count = serializers.IntegerField()
    viewer_result = serializers.CharField(read_only=True, allow_null=True)
    server_time = serializers.DateTimeField()

    class Meta(AuctionDetailSerializer.Meta):
        fields = AuctionDetailSerializer.Meta.fields + (
            "product_id", "listing_type", "current_bid", "minimum_next_bid",
            "buy_now_price", "bid_count", "viewer_result", "server_time",
        )
        read_only_fields = fields

    def get_minimum_next_bid(self, auction):
        """A bid at the opening price still counts as a first bid."""
        minimum = minimum_bid_amount(auction, has_bids=auction.bid_count > 0)
        return format(minimum, ".2f")

    def get_buy_now_price(self, auction):
        """A historical round's product may have since switched to fixed price."""
        product = auction.product_unit.product
        if product.listing_type == ListingType.AUCTION_BUY_NOW:
            return format(product.price, ".2f")
        return None


class AcceptedBidSerializer(serializers.ModelSerializer):
    """Return a receipt for the caller's accepted bid."""

    class Meta:
        model = Bid
        fields = ("id", "amount", "created_at")
        read_only_fields = fields


class BidHistorySerializer(AcceptedBidSerializer):
    """Expose bids without loading user profiles or disclosing account identifiers."""

    bidder = serializers.SerializerMethodField()

    class Meta(AcceptedBidSerializer.Meta):
        fields = AcceptedBidSerializer.Meta.fields + ("bidder",)
        read_only_fields = fields

    def get_bidder(self, bid):
        """Scope the keyed alias to one round so public IDs cannot link accounts."""
        alias = salted_hmac(
            "auctions.public-bidder", f"{bid.auction_id}:{bid.bidder_id}", algorithm="sha256",
        ).hexdigest()[:16]
        return f"Bidder {alias.upper()}"


class WonAuctionSerializer(serializers.ModelSerializer):
    """Show the winner their reserved or paid instrument and associated order."""

    product_id = serializers.IntegerField(source="product_unit.product_id")
    product_name = serializers.CharField(source="product_unit.product.name")
    image = ProductImageField(source="product_unit.product.image")
    winning_price = serializers.DecimalField(source="current_price", max_digits=12, decimal_places=2)
    payment_required = serializers.SerializerMethodField()
    payment_completed = serializers.SerializerMethodField()
    order_id = serializers.IntegerField(allow_null=True)

    class Meta:
        model = Auction
        fields = (
            "id", "product_id", "product_name", "image", "winning_price", "end_time",
            "status", "payment_required", "payment_completed", "order_id",
        )
        read_only_fields = fields

    def get_payment_required(self, auction):
        """A declined attempt leaves the winner's reservation in place."""
        return auction.status == AuctionStatus.AWAITING_PAYMENT

    def get_payment_completed(self, auction):
        """The winner payment service marks the round sold only on success."""
        return auction.status == AuctionStatus.SOLD
