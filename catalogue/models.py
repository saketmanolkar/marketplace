from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models


# Store short codes in the database and use readable labels in forms.
class CategoryName(models.TextChoices):
    STRING = "STRING", "String Instruments"
    PERCUSSION = "PERCUSSION", "Percussion Instruments"
    KEYBOARD = "KEYBOARD", "Keyboard Instruments"
    WIND = "WIND", "Wind Instruments"


# A later data migration will create the four categories sellers can select.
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


class ProductQuerySet(models.QuerySet):
    def available(self):
        # OuterRef links the unit search to the current product's primary key.
        unsold = ProductUnit.objects.filter(product_id=models.OuterRef("pk"), sold=False)
        # EXISTS returns each listing once, even when several units are unsold.
        return self.filter(models.Exists(unsold))


# One listing holds the details shared by identical instruments from one seller.
class Product(models.Model):
    # The seller is the account that owns this listing. Protect it while listings exist.
    seller = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="products",
    )
    # Use an existing category and prevent its deletion while a listing uses it.
    category = models.ForeignKey(
        Category, on_delete=models.PROTECT, related_name="products"
    )
    # Different listings can share a name, even when they have the same seller.
    name = models.CharField(max_length=200)
    description = models.TextField()

    # Instruments have different specifications. Each listing starts with its own {}.
    specifications = models.JSONField(default=dict, blank=True)
    # Store exact monetary amounts with two decimal places and a minimum of 0.01.
    price = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    # Use a fixed price unless the seller selects an auction.
    listing_type = models.CharField(
        max_length=20, choices=ListingType, default=ListingType.FIXED_PRICE
    )
    # Store one image per listing under the products/ folder.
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
            # Reject free listings and negative prices.
            models.CheckConstraint(
                condition=models.Q(price__gt=0),
                name="catalogue_product_positive_price",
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

    def clean(self):
        super().clean()
        # Collect field errors so the seller can correct them together.
        errors = {}
        if not self.name or not self.name.strip():
            errors["name"] = "Enter a product name."
        # JSON also supports lists and numbers. Specifications need key-value pairs.
        if not isinstance(self.specifications, dict):
            errors["specifications"] = "Specifications must be a JSON object."


        # Block switching a multi-unit listing to an auction. Sold units count too.
        if self.pk is not None and self.listing_type in AUCTION_TYPES:
            units = ProductUnit.objects.filter(product_id=self.pk)
            # Skip the first unit and check for a second without counting all units.
            if units[1:2].exists():
                errors["listing_type"] = "An auction can have at most one unit."
        if errors:
            raise ValidationError(errors)

    def save(self, **kwargs):
        # Run field validation and clean() before saving. PostgreSQL still enforces
        # the constraints, so Django can skip a separate query for each one.
        self.full_clean(validate_constraints=False)
        super().save(**kwargs)

    @property
    def available_units(self):
        # An unsaved listing has no stored units to look up.
        if self._state.adding or self.pk is None:
            return 0
        # Count unsold instruments directly to avoid storing a second inventory total.
        return self.units.filter(sold=False).count()

    @property
    def is_available(self):
        if self._state.adding or self.pk is None:
            return False
        # One unsold unit is enough, so the database can stop at the first match.
        return self.units.filter(sold=False).exists()

    def __str__(self):
        return self.name


# Each row tracks one physical instrument, even when several share a listing.
class ProductUnit(models.Model):
    # product.units lists the instruments. Deleting the listing removes its units.
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="units")
    # New instruments are available until marked as sold.
    sold = models.BooleanField(default=False)

    def clean(self):
        super().clean()
        # Field validation reports a missing product. There are no units to check yet.
        if self.product_id is None:
            return

        # Exclude this unit so it can be edited. Other units count even if sold.
        # Two simultaneous inserts can both pass this check before either is saved.
        other_auction_units = ProductUnit.objects.filter(
            product_id=self.product_id, product__listing_type__in=AUCTION_TYPES
        ).exclude(pk=self.pk)
        if other_auction_units.exists():
            raise ValidationError({"product": "An auction can have at most one unit."})

    def save(self, **kwargs):
        # Enforce the auction limit on ordinary saves, including edits to existing units.
        self.full_clean()
        super().save(**kwargs)

    def __str__(self):
        # The unit ID distinguishes identical instruments under the same listing.
        status = "Sold" if self.sold else "Available"
        return f"{self.product} – Unit {self.pk} ({status})"
