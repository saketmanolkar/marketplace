# Check payment timestamps with datetime and express money limits as exact decimals.
from datetime import datetime
from decimal import Decimal

# Link carts and orders to the configured account model.
from django.conf import settings
# Use field validators for price limits and ValidationError for inconsistent purchase details.
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
# Django declares database constraints here and supplies timezone-aware creation times.
from django.db import models
from django.utils import timezone

# An order line can refer to an auction round and always identifies one physical unit.
from auctions.models import Auction
from catalogue.models import ListingType, Product, ProductUnit


# Each account can have at most one cart. A cart line requests a quantity of a product.
class Cart(models.Model):
    id = models.BigAutoField(primary_key=True)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="cart"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, **kwargs):
        self.full_clean()
        super().save(**kwargs)

    def __str__(self):
        return f"Cart #{self.pk}"


class CartItem(models.Model):
    id = models.BigAutoField(primary_key=True)
    # The unique (cart, product) index already covers lookups by cart.
    cart = models.ForeignKey(Cart, on_delete=models.CASCADE, related_name="items", db_index=False)
    # A cart requests a listing at its current price. It never reserves a physical unit.
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="cart_items")
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["cart", "product"], name="cart_unique_product"),
            models.CheckConstraint(
                condition=models.Q(quantity__gt=0), name="cart_positive_quantity"
            ),
        ]

    def clean(self):
        super().clean()
        if self.product_id is None:
            return
        # Read the current listing type even if a cached product has changed.
        kind = (
            Product.objects.filter(pk=self.product_id)
            .values_list("listing_type", flat=True)
            .first()
        )
        if kind == ListingType.AUCTION:
            raise ValidationError({"product": "Auction-only listings cannot be added to a cart."})
        if kind == ListingType.AUCTION_BUY_NOW and self.quantity != 1:
            raise ValidationError({"quantity": "A Buy Now listing has exactly one instrument."})

    def save(self, **kwargs):
        self.full_clean()
        super().save(**kwargs)

    def __str__(self):
        return f"{self.product} × {self.quantity}"


# Track the order and its payment separately so a failed attempt can remain on record.
class OrderStatus(models.TextChoices):
    PENDING = "PENDING", "Pending"
    CONFIRMED = "CONFIRMED", "Confirmed"
    CANCELLED = "CANCELLED", "Cancelled"


class PaymentStatus(models.TextChoices):
    PENDING = "PENDING", "Pending"
    PAID = "PAID", "Paid"
    FAILED = "FAILED", "Failed"


class Order(models.Model):
    id = models.BigAutoField(primary_key=True)
    # Protect purchase history from deletion when an account is removed.
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="orders", db_index=False
    )
    total_amount = models.DecimalField(
        max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))]
    )
    status = models.CharField(max_length=12, choices=OrderStatus, default=OrderStatus.PENDING)
    payment_status = models.CharField(
        max_length=12, choices=PaymentStatus, default=PaymentStatus.PENDING
    )
    # Set this before validation so a first save can also check the payment time.
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    updated_at = models.DateTimeField(auto_now=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        default_permissions = ("view",)
        indexes = [
            models.Index(fields=["user", "-created_at", "-id"], name="order_user_history"),
            models.Index(fields=["status"], name="order_status_idx"),
            models.Index(fields=["payment_status"], name="order_payment_status_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(total_amount__gt=0), name="order_positive_total"
            ),
            # Only a paid order can be confirmed. All other states have no payment time.
            models.CheckConstraint(
                condition=models.Q(
                    status=OrderStatus.CONFIRMED,
                    payment_status=PaymentStatus.PAID,
                    paid_at__isnull=False,
                )
                | models.Q(
                    status__in=[OrderStatus.PENDING, OrderStatus.CANCELLED],
                    payment_status__in=[PaymentStatus.PENDING, PaymentStatus.FAILED],
                    paid_at__isnull=True,
                ),
                name="order_valid_payment_state",
                violation_error_message="Only confirmed orders can be paid and must have a payment time.",
            ),
            models.CheckConstraint(
                condition=models.Q(paid_at__isnull=True)
                | models.Q(paid_at__gte=models.F("created_at")),
                name="order_payment_after_creation",
                violation_error_message="Payment cannot precede order creation.",
            ),
        ]

    def clean(self):
        super().clean()
        for field in ("created_at", "paid_at"):
            value = getattr(self, field)
            if isinstance(value, datetime) and timezone.is_naive(value):
                raise ValidationError({field: "Use a timezone-aware date and time."})

    def save(self, **kwargs):
        # full_clean also checks the allowed combinations of payment fields above.
        self.full_clean()
        super().save(**kwargs)

    def __str__(self):
        return f"Order #{self.pk}"


# The purchase method determines whether an order line needs an auction reference.
class PurchaseType(models.TextChoices):
    FIXED_PRICE = "FIXED_PRICE", "Fixed Price"
    BUY_NOW = "BUY_NOW", "Buy Now"
    AUCTION_WIN = "AUCTION_WIN", "Auction Win"


class OrderItem(models.Model):
    id = models.BigAutoField(primary_key=True)
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="items", db_index=False)
    # A unit may appear again after a failed or cancelled order.
    product_unit = models.ForeignKey(
        ProductUnit, on_delete=models.PROTECT, related_name="order_items", db_index=False
    )
    auction = models.ForeignKey(
        Auction, on_delete=models.PROTECT, related_name="order_items", null=True, blank=True
    )
    # Record the agreed price so future listing changes cannot change past purchases.
    purchase_price = models.DecimalField(
        max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))]
    )
    purchase_type = models.CharField(max_length=12, choices=PurchaseType)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        default_permissions = ("view",)
        indexes = [
            models.Index(fields=["product_unit", "-created_at", "-id"], name="order_unit_history"),
        ]
        constraints = [
            models.UniqueConstraint(fields=["order", "product_unit"], name="order_unique_unit"),
            models.CheckConstraint(
                condition=models.Q(purchase_price__gt=0), name="order_item_positive_price"
            ),
            models.CheckConstraint(
                condition=models.Q(purchase_type=PurchaseType.FIXED_PRICE, auction__isnull=True)
                | models.Q(
                    purchase_type__in=[PurchaseType.BUY_NOW, PurchaseType.AUCTION_WIN],
                    auction__isnull=False,
                ),
                name="order_item_valid_purchase",
                violation_error_message="Only Buy Now and auction wins require an auction.",
            ),
        ]

    def clean(self):
        super().clean()
        if not self._state.adding:
            # Later catalogue or auction edits must never rewrite a recorded purchase.
            original = OrderItem.objects.get(pk=self.pk)
            fields = (
                "order_id",
                "product_unit_id",
                "auction_id",
                "purchase_price",
                "purchase_type",
            )
            if any(getattr(original, field) != getattr(self, field) for field in fields):
                raise ValidationError("Recorded purchase details cannot be changed.")
            return

        listing_types = {
            PurchaseType.FIXED_PRICE: ListingType.FIXED_PRICE,
            PurchaseType.BUY_NOW: ListingType.AUCTION_BUY_NOW,
        }
        required = listing_types.get(self.purchase_type)
        if (
            required
            and not ProductUnit.objects.filter(
                pk=self.product_unit_id, product__listing_type=required
            ).exists()
        ):
            raise ValidationError({"product_unit": "Choose a unit with the matching listing type."})

        if self.auction_id is None:
            return  # The purchase type constraint checks when an auction is required.
        auction = Auction.objects.filter(pk=self.auction_id).first()
        if not auction or auction.product_unit_id != self.product_unit_id:
            raise ValidationError({"auction": "The auction must belong to this instrument."})
        # An auction win must belong to the winning customer and use the final auction price.
        if self.purchase_type == PurchaseType.AUCTION_WIN:
            if (
                auction.winner_id is None
                or not Order.objects.filter(pk=self.order_id, user_id=auction.winner_id).exists()
            ):
                raise ValidationError({"order": "The customer must be the auction winner."})
            if self.purchase_price != auction.current_price:
                raise ValidationError({"purchase_price": "Enter the final winning price."})

    def save(self, **kwargs):
        self.full_clean()
        super().save(**kwargs)

    def __str__(self):
        return f"Order #{self.order_id} – Unit #{self.product_unit_id}"
