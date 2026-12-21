# Use an exact decimal value for the smallest allowed purchase price.
from decimal import Decimal

# Field validators check individual prices. ValidationError also reports invalid field combinations.
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
# Django models describe the tables, and atomic saves keep inventory checks under lock.
from django.db import models, transaction


# Store short codes in the database and use readable labels in forms.
class CategoryName(models.TextChoices):
    STRING = "STRING", "String Instruments"
    PERCUSSION = "PERCUSSION", "Percussion Instruments"
    KEYBOARD = "KEYBOARD", "Keyboard Instruments"
    WIND = "WIND", "Wind Instruments"


# The data migration supplies the four categories used by the catalogue.
class Category(models.Model):
    # Each code can appear only once. Django supplies a separate primary key.
    name = models.CharField(max_length=20, choices=CategoryName, unique=True)

    class Meta:
        verbose_name_plural = "categories"
        # Reject unknown codes even when a write skips Django's validation.
        constraints = [
            models.CheckConstraint(
                condition=models.Q(name__in=CategoryName.values),
                name="catalogue_category_valid_name",
            ),
        ]

    def save(self, **kwargs):
        # Django's save() skips validation. Check choices and uniqueness first.
        # The choices already cover the database check for allowed names.
        self.full_clean(validate_constraints=False)
        super().save(**kwargs)

    def __str__(self):
        # Show "String Instruments" when the stored code is "STRING".
        return self.get_name_display()


# A listing has one selling method, shared by all its physical units.
class ListingType(models.TextChoices):
    FIXED_PRICE = "FIXED_PRICE", "Fixed Price"
    AUCTION = "AUCTION", "Auction"
    AUCTION_BUY_NOW = "AUCTION_BUY_NOW", "Auction with Buy Now"


# Both auction types share the same one-unit limit.
AUCTION_TYPES = (ListingType.AUCTION, ListingType.AUCTION_BUY_NOW)


def normalize_tags(tags):
    """Keep the first spelling of each keyword and enforce the limit after deduplication."""
    if not isinstance(tags, list):
        raise ValidationError("Enter a list of tags.")
    unique = {}
    for tag in tags:
        if not isinstance(tag, str) or not tag.strip() or "\x00" in tag:
            raise ValidationError("Each tag must be a non-empty string.")
        tag = tag.strip()
        unique.setdefault(tag.casefold(), tag)
    if len(unique) > 8:
        raise ValidationError("Enter at most 8 unique tags.")
    return list(unique.values())


class ProductQuerySet(models.QuerySet):
    def available(self):
        # OuterRef links the unit search to the current product's primary key.
        available = ProductUnit.objects.available().filter(product_id=models.OuterRef("pk"))
        # EXISTS returns each listing once, even when several units are unsold.
        return self.filter(models.Exists(available))


# One store listing holds the details shared by its physical instruments.
class Product(models.Model):
    # Use an existing category and prevent its deletion while a listing uses it.
    category = models.ForeignKey(
        Category, on_delete=models.PROTECT, related_name="products"
    )
    # The product ID distinguishes listings with the same name.
    name = models.CharField(max_length=200)
    description = models.TextField()

    # Instruments have different specifications. Each listing starts with its own {}.
    # Each instrument can have different attributes. A callable gives each listing its own dict.
    specifications = models.JSONField(default=dict, blank=True)
    # Descriptive keywords that improve product discovery and search.
    tags = models.JSONField(default=list, blank=True)
    # Only listings with an immediate purchase option have a product price.
    price = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    # Fixed price is the default for new listings.
    listing_type = models.CharField(
        max_length=20, choices=ListingType, default=ListingType.FIXED_PRICE
    )
    # Store one image per listing under the products/ folder.
    # Store the relative path here. The storage backend handles the uploaded file.
    image = models.ImageField(upload_to="products/")
    # Record creation once and refresh the update time on ordinary saves.
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # Allow Product.objects.available() and combinations with other filters.
    objects = ProductQuerySet.as_manager()

    class Meta:
        # PostgreSQL enforces these rules even when code bypasses save().
        constraints = [
            # Require at least one character other than whitespace.
            models.CheckConstraint(
                condition=models.Q(name__regex=r"\S"),
                name="catalogue_product_nonblank_name",
            ),
            # Check NULL explicitly because a comparison with SQL NULL is unknown.
            models.CheckConstraint(
                condition=models.Q(listing_type=ListingType.AUCTION, price__isnull=True)
                | models.Q(
                    listing_type__in=[ListingType.FIXED_PRICE, ListingType.AUCTION_BUY_NOW],
                    price__isnull=False, price__gt=0,
                ),
                name="catalogue_product_listing_price",
            ),
            # Use the same selling methods as the field choices.
            models.CheckConstraint(
                condition=models.Q(listing_type__in=ListingType.values),
                name="catalogue_product_valid_listing_type",
            ),
            # In PostgreSQL, only a JSON object contains the empty object {}.
            models.CheckConstraint(
                condition=models.Q(specifications__contains={}),
                name="catalogue_product_specs_object",
            ),
        ]

    def ongoing_auction(self):
        # Import locally because the auction models also depend on these catalogue models.
        from auctions.models import ONGOING, Auction

        return Auction.objects.select_related("product_unit__product").filter(
            product_unit__product_id=self.pk, status__in=ONGOING
        ).first()

    def clean(self):
        super().clean()
        # Report all field errors together in the admin form.
        errors = {}
        if not self.name or not self.name.strip():
            errors["name"] = "Enter a product name."
        # JSON also supports lists and numbers. Specifications need key-value pairs.
        try:
            self.tags = normalize_tags(self.tags)
        except ValidationError as error:
            errors["tags"] = error.messages
        if not isinstance(self.specifications, dict):
            errors["specifications"] = "Specifications must be a JSON object."

        if self.listing_type == ListingType.AUCTION:
            if self.price is not None:
                errors["price"] = "Leave the product price empty for an auction."
        elif self.price is None:
            errors["price"] = "Enter a purchase price."

        if not self._state.adding:
            auction = self.ongoing_auction()
            if auction:
                previous = auction.product_unit.product
                if previous.listing_type != self.listing_type:
                    errors["listing_type"] = "Cannot switch listing type during an ongoing auction."
                if previous.price != self.price and not auction.configurable:
                    errors["price"] = "The Buy Now price is locked once the auction starts."

        # Block switching a multi-unit listing to an auction. Sold units count too.
        if self.pk is not None and self.listing_type in AUCTION_TYPES:
            units = ProductUnit.objects.filter(product_id=self.pk)
            # Skip the first unit and check for a second without counting all units.
            if units[1:2].exists():
                errors["listing_type"] = "An auction can have at most one unit."
        if errors:
            raise ValidationError(errors)

    @transaction.atomic
    def save(self, **kwargs):
        if not self._state.adding:
            Product.objects.select_for_update().get(pk=self.pk)
        # Run field validation and clean() before saving. PostgreSQL still enforces
        # the constraints, so Django can skip a separate query for each one.
        self.full_clean(validate_constraints=False)
        super().save(**kwargs)

    @property
    def available_units(self):
        # An unsaved listing has no stored units to look up.
        if self._state.adding or self.pk is None:
            return 0
        return self.units.available().count()

    @property
    def is_available(self):
        if self._state.adding or self.pk is None:
            return False
        # One unsold unit is enough, so the database can stop at the first match.
        return self.units.available().exists()

    def __str__(self):
        return self.name


class ProductUnitQuerySet(models.QuerySet):
    def available(self):
        # Load the status only when this query runs to avoid a circular import at startup.
        from auctions.models import AuctionStatus

        # A winner has the exclusive claim while payment is pending.
        return self.filter(sold=False).exclude(auctions__status=AuctionStatus.AWAITING_PAYMENT)


# Each row tracks one physical instrument, even when several share a listing.
class ProductUnit(models.Model):
    # product.units lists the instruments. Deleting the listing removes its units.
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="units")
    # New instruments are available until marked as sold.
    sold = models.BooleanField(default=False)
    # Expose available() on both ProductUnit.objects and the related product.units manager.
    objects = ProductUnitQuerySet.as_manager()

    def clean(self):
        super().clean()
        # Field validation reports a missing product. There are no units to check yet.
        if self.product_id is None:
            return

        if not self._state.adding:
            # Check auction history before moving or marking an existing unit sold.
            from auctions.models import ONGOING

            if self.auctions.exclude(product_unit__product_id=self.product_id).exists():
                raise ValidationError("A unit with auction history cannot change products.")
            if self.sold and self.auctions.filter(status__in=ONGOING).exists():
                raise ValidationError({"sold": "This unit still has an ongoing auction."})

        # Exclude this unit so it can be edited. Other units count even if sold.
        # Two simultaneous inserts can both pass this check before either is saved.
        other_auction_units = ProductUnit.objects.filter(
            product_id=self.product_id, product__listing_type__in=AUCTION_TYPES
        ).exclude(pk=self.pk)
        if other_auction_units.exists():
            raise ValidationError({"product": "An auction can have at most one unit."})

    @transaction.atomic
    def save(self, **kwargs):
        if self.product_id:
            Product.objects.select_for_update().filter(pk=self.product_id).first()
        # Enforce the auction limit on ordinary saves, including edits to existing units.
        self.full_clean()
        super().save(**kwargs)

    def __str__(self):
        # The unit ID distinguishes identical instruments under the same listing.
        status = "Sold" if self.sold else "Unsold"
        return f"{self.product} – Unit {self.pk} ({status})"
