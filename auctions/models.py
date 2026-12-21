# Validate time boundaries with datetime and express minimum prices exactly with Decimal.
from datetime import datetime
from decimal import Decimal

# Use the configured user model for both bidders and winners.
from django.conf import settings
# Validators give field-level feedback before writes reach PostgreSQL.
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
# Transactions keep the rows locked while Django checks time and inventory rules.
from django.db import models, transaction
from django.utils import timezone

# The listing sets the selling method. Each auction tracks a specific physical unit.
from catalogue.models import AUCTION_TYPES, Product, ProductUnit


class AuctionStatus(models.TextChoices):
    SCHEDULED = "SCHEDULED", "Scheduled"
    ACTIVE = "ACTIVE", "Active"
    AWAITING_PAYMENT = "AWAITING_PAYMENT", "Awaiting payment"
    SOLD = "SOLD", "Sold"
    UNSOLD = "UNSOLD", "Unsold"
    CANCELLED = "CANCELLED", "Cancelled"


# A winner awaiting payment still has a claim on the instrument.
ONGOING = (AuctionStatus.SCHEDULED, AuctionStatus.ACTIVE, AuctionStatus.AWAITING_PAYMENT)
# After opening, only the schedule of a round without bids can change.
TIME_FIELDS = ("start_time", "end_time")
CONFIG_FIELDS = ("starting_price", "reserve_price", "minimum_increment", *TIME_FIELDS)


class Auction(models.Model):
    # Preserve earlier attempts when an unsold instrument is auctioned again.
    product_unit = models.ForeignKey(ProductUnit, on_delete=models.PROTECT, related_name="auctions")
    starting_price = models.DecimalField(
        max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))]
    )
    reserve_price = models.DecimalField(max_digits=12, decimal_places=2)
    minimum_increment = models.DecimalField(
        max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))]
    )
    current_price = models.DecimalField(max_digits=12, decimal_places=2, blank=True)
    start_time = models.DateTimeField()
    end_time = models.DateTimeField()
    status = models.CharField(
        max_length=20, choices=AuctionStatus, default=AuctionStatus.SCHEDULED
    )
    winner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="auctions_won",
        null=True, blank=True, default=None,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=AuctionStatus.values), name="auction_valid_status"
            ),
            models.CheckConstraint(
                condition=models.Q(starting_price__gt=0, minimum_increment__gt=0),
                name="auction_positive_prices",
            ),
            models.CheckConstraint(
                condition=models.Q(reserve_price__gte=models.F("starting_price")),
                name="auction_reserve_at_least_start",
            ),
            models.CheckConstraint(
                condition=models.Q(current_price__gte=models.F("starting_price")),
                name="auction_current_at_least_start",
            ),
            models.CheckConstraint(
                condition=~models.Q(status=AuctionStatus.SCHEDULED)
                | models.Q(current_price=models.F("starting_price"), winner__isnull=True),
                name="auction_scheduled_defaults",
            ),
            models.CheckConstraint(
                condition=models.Q(end_time__gt=models.F("start_time")),
                name="auction_valid_times",
            ),
            # PostgreSQL enforces this even if two requests arrive together.
            models.UniqueConstraint(
                fields=["product_unit"], condition=models.Q(status__in=ONGOING),
                name="auction_one_ongoing_per_unit",
                violation_error_message="This unit already has an ongoing auction.",
            ),
        ]

    @property
    def configurable(self):
        return self.status == AuctionStatus.SCHEDULED and self.start_time > timezone.now()

    @property
    def can_edit_times(self):
        now = timezone.now()
        return (
            self.status in (AuctionStatus.SCHEDULED, AuctionStatus.ACTIVE)
            and (self.configurable or self.start_time <= now < self.end_time)
            and not (self.has_bids if hasattr(self, "has_bids") else self.bids.exists())
        )

    def clean(self):
        super().clean()
        errors = {}
        scheduling = self._state.adding
        # Start at the opening price even though the bid history is still empty.
        if self._state.adding:
            if self.current_price is None:
                self.current_price = self.starting_price
            if self.current_price != self.starting_price:
                errors["current_price"] = "Start at the opening price."
            if self.winner_id is not None:
                errors["winner"] = "A new auction cannot have a winner."
            if self.status != AuctionStatus.SCHEDULED:
                errors["status"] = "New auctions must be scheduled."
        else:
            previous = Auction.objects.get(pk=self.pk)
            scheduling = (
                self.start_time != previous.start_time
                or self.end_time != previous.end_time
                or (self.status == AuctionStatus.SCHEDULED and previous.status != self.status)
            )
            if self.product_unit_id != previous.product_unit_id:
                errors["product_unit"] = "An auction cannot be moved to another unit."
            changed = {field for field in CONFIG_FIELDS if getattr(self, field) != getattr(previous, field)}
            if changed and not previous.configurable:
                if changed.difference(TIME_FIELDS) or not previous.can_edit_times:
                    errors["__all__"] = "This auction is locked."
                elif "start_time" in changed and self.status != AuctionStatus.SCHEDULED:
                    errors["start_time"] = "A rescheduled auction must return to Scheduled."

        # Field validation may already have rejected a malformed decimal or date.
        if all(isinstance(p, Decimal) and p.is_finite() for p in (self.reserve_price, self.starting_price)):
            if self.reserve_price < self.starting_price:
                errors["reserve_price"] = "The reserve must be at least the starting price."
        for field in ("start_time", "end_time"):
            value = getattr(self, field)
            if isinstance(value, datetime) and timezone.is_naive(value):
                errors[field] = "Use a timezone-aware date and time."
        times = (self.start_time, self.end_time)
        if all(isinstance(t, datetime) and timezone.is_aware(t) for t in times):
            # Lifecycle transitions and bids must still work after the start.
            if scheduling and self.start_time <= timezone.now():
                errors["start_time"] = "Choose a start time in the future."
            if self.end_time <= self.start_time:
                errors["end_time"] = "End time must be after start time."

        if self.product_unit_id and (self._state.adding or self.status in ONGOING):
            unit = ProductUnit.objects.select_related("product").filter(pk=self.product_unit_id).first()
            if unit:
                if unit.product.listing_type not in AUCTION_TYPES:
                    errors["product_unit"] = "Choose an auction listing."
                elif unit.sold or unit.auctions.filter(status=AuctionStatus.SOLD).exists():
                    errors["product_unit"] = "A sold instrument cannot be auctioned."
                elif unit.product.units.count() != 1:
                    errors["product_unit"] = "An auction listing needs exactly one unit."
        if errors:
            raise ValidationError(errors)

    @transaction.atomic
    def save(self, **kwargs):
        # Use the same lock order as the catalogue service, including direct ORM saves.
        if self.product_unit_id:
            Product.objects.select_for_update().filter(units__pk=self.product_unit_id).first()
        if not self._state.adding:
            Auction.objects.select_for_update().get(pk=self.pk)
        self.full_clean()
        super().save(**kwargs)

    def __str__(self):
        return f"{self.product_unit} – {self.get_status_display()}"


# The placement service applies bidding rules. This model stores each accepted amount.
class Bid(models.Model):
    id = models.BigAutoField(primary_key=True)
    # The composite indexes below also cover lookups by each foreign key.
    auction = models.ForeignKey(
        Auction, on_delete=models.PROTECT, related_name="bids", db_index=False
    )
    bidder = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="bids", db_index=False
    )
    amount = models.DecimalField(
        max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))]
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        # Only grant a view permission by default. A database trigger also protects bulk writes.
        default_permissions = ("view",)
        constraints = [
            models.CheckConstraint(condition=models.Q(amount__gt=0), name="bid_positive_amount"),
        ]
        indexes = [
            # The ID breaks ties when two timestamps or amounts are equal.
            models.Index(fields=["auction", "-created_at", "-id"], name="bid_auction_history"),
            models.Index(fields=["auction", "-amount", "id"], name="bid_auction_highest"),
            models.Index(fields=["bidder", "-created_at", "-id"], name="bid_bidder_history"),
        ]

    def save(self, **kwargs):
        if not self._state.adding:
            raise ValidationError("Recorded bids cannot be changed.")
        self.full_clean(validate_constraints=False)
        # Never let a supplied primary key overwrite an existing bid.
        kwargs["force_insert"] = True
        super().save(**kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Recorded bids cannot be deleted.")

    def __str__(self):
        return f"Bid #{self.pk} – Auction #{self.auction_id} – {self.amount}"
