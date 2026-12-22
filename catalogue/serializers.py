"""Validate grid parameters and explicitly allow only public catalogue fields."""

from rest_framework import serializers

from auctions.models import Auction

from .models import Category, Product


class ProductQuerySerializer(serializers.Serializer):
    """Normalize whitespace and reject invalid filters before constructing SQL."""

    search = serializers.CharField(required=False, allow_blank=True, trim_whitespace=True)
    # DRF IntegerField also accepts "1.0". IDs must use whole-number notation.
    category = serializers.RegexField(
        r"^[0-9]{1,19}\Z", required=False,
        error_messages={"invalid": "Enter a positive integer category ID."},
    )
    sort = serializers.ChoiceField(
        choices=("price", "-price", "newest", "ending_soon"), default="newest",
    )

    def validate_category(self, value):
        """Keep the ID within PostgreSQL's positive signed bigint range."""
        category_id = int(value)
        if not 0 < category_id < 2**63:
            raise serializers.ValidationError("Enter a positive integer category ID.")
        return category_id


class CategorySerializer(serializers.ModelSerializer):
    """Use the model's human-readable instrument family alongside its database ID."""

    name = serializers.CharField(source="get_name_display", read_only=True)

    class Meta:
        model = Category
        fields = ("id", "name")
        read_only_fields = fields


class AuctionSummarySerializer(serializers.ModelSerializer):
    """Show round timing and market eligibility independent of the visitor's account."""

    is_expired = serializers.BooleanField(read_only=True)
    can_bid = serializers.BooleanField(read_only=True)
    can_buy_now = serializers.BooleanField(read_only=True)

    class Meta:
        model = Auction
        fields = (
            "id", "status", "start_time", "end_time", "current_price",
            "is_expired", "can_bid", "can_buy_now",
        )
        read_only_fields = fields


class AuctionDetailSerializer(AuctionSummarySerializer):
    """Show the reserve and whether the highest accepted bid meets it."""

    reserve_met = serializers.SerializerMethodField()

    class Meta(AuctionSummarySerializer.Meta):
        fields = AuctionSummarySerializer.Meta.fields + (
            "starting_price", "reserve_price", "reserve_met", "minimum_increment",
        )
        read_only_fields = fields

    def get_reserve_met(self, auction):
        # The opening price alone cannot win, even when it equals the reserve.
        return auction.highest_bid is not None and auction.highest_bid >= auction.reserve_price


class ProductImageField(serializers.ImageField):
    """Let the frontend fall back to a placeholder even for a stale upload name."""

    def to_representation(self, image):
        """Check local storage without opening the image or returning its filesystem path."""
        if not image or not image.storage.exists(image.name):
            return None
        return super().to_representation(image)


class ProductListSerializer(serializers.ModelSerializer):
    """Serialize one grid item using the annotated stock and batched auction data."""

    category = CategorySerializer(read_only=True)
    # With DRF's request context, ImageField builds an absolute storage URL.
    image = ProductImageField(read_only=True, use_url=True)
    available_quantity = serializers.IntegerField(read_only=True)
    is_available = serializers.SerializerMethodField()
    can_purchase = serializers.BooleanField(read_only=True)
    auction = AuctionSummarySerializer(read_only=True, allow_null=True)
    # Keep the accepted amount separate from Auction.current_price and the
    # fixed or Buy Now amount in Product.price. DRF renders decimals as strings.
    current_bid = serializers.DecimalField(
        source="auction.highest_bid", max_digits=12, decimal_places=2,
        read_only=True, allow_null=True,
    )

    class Meta:
        model = Product
        fields = (
            "id", "name", "category", "image", "listing_type", "price", "current_bid",
            "available_quantity", "is_available", "can_purchase", "auction", "created_at",
        )
        read_only_fields = fields

    def get_is_available(self, product):
        """Report physical stock like the cart, without calling the per-row model query."""
        return product.available_quantity > 0


class ProductDetailSerializer(ProductListSerializer):
    """Include full specifications and round terms on the individual product page."""

    auction = AuctionDetailSerializer(read_only=True, allow_null=True)

    class Meta(ProductListSerializer.Meta):
        fields = ProductListSerializer.Meta.fields + ("description", "specifications", "tags", "updated_at")
        read_only_fields = fields
