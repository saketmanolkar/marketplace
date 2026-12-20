# Read the batch limit from settings and report invalid stock requests to the caller.
from django.conf import settings
from django.core.exceptions import ValidationError
# An atomic save rolls back the listing, new units and auction terms together.
from django.db import transaction

# Only copy editable terms so an admin edit cannot replace lifecycle state.
from auctions.models import CONFIG_FIELDS

# Listing type determines how many physical units the service can create.
from .models import AUCTION_TYPES, ListingType, Product, ProductUnit


def stock_limit():
    # Limit each submission, not the total inventory. Override in Django settings.
    return getattr(settings, "CATALOGUE_MAX_UNITS_PER_SAVE", 1000)


def validate_stock(quantity, listing_type, current):
    """Compare the submitted listing type with the stored product, if any."""
    creating = current is None
    minimum = 1 if creating else 0
    if type(quantity) is not int or not minimum <= quantity <= stock_limit():
        raise ValidationError(f"Enter a whole number from {minimum} to {stock_limit()}.")
    if creating and listing_type in AUCTION_TYPES and quantity != 1:
        raise ValidationError("An auction must start with exactly one unit.")
    if creating:
        return
    # Restocking and changing the selling method must happen in separate saves.
    if quantity and (
        current.listing_type != ListingType.FIXED_PRICE or listing_type != ListingType.FIXED_PRICE
    ):
        raise ValidationError("Stock can only be added to an existing fixed-price listing.")
    # Never silently create inventory when editing a listing that has no units.
    if (
        current.listing_type == ListingType.FIXED_PRICE
        and listing_type in AUCTION_TYPES
        and not current.units.exists()
    ):
        raise ValidationError("Add one unit and save before switching to an auction.")


@transaction.atomic
def save_product_with_stock(product, quantity, *, auction=None):
    """Save the listing, physical inventory and any auction terms together."""
    current = None
    if not product._state.adding:
        # Serialize stock additions and listing conversions on the same product.
        current = Product.objects.select_for_update().get(pk=product.pk)

    # bulk_create skips ProductUnit.clean(), so check the rules under the lock.
    validate_stock(quantity, product.listing_type, current)
    if product.listing_type in AUCTION_TYPES:
        if auction is None and (current is None or current.listing_type not in AUCTION_TYPES):
            raise ValidationError("Enter the auction configuration.")
    elif auction is not None:
        raise ValidationError("A fixed-price listing cannot have an auction.")

    # Product.save rechecks the existing unit count on conversion to an auction.
    product.save(force_insert=current is None)
    # Each requested instrument becomes a row. Batching limits the size of each insert.
    if quantity:
        ProductUnit.objects.bulk_create(
            [ProductUnit(product=product, sold=False) for _ in range(quantity)],
            batch_size=250,
        )

    if auction is not None:
        # A new round uses the existing instrument, including after an unsuccessful sale.
        # Use the same lock order as bidding and closing. Lock product, then unit, then auction.
        unit = product.units.select_for_update().first()
        if not unit:
            raise ValidationError("An auction requires a physical unit.")
        if auction._state.adding:
            auction.product_unit = unit
        else:
            # Read the latest lifecycle state under lock before applying form values.
            current_auction = unit.auctions.select_for_update().filter(pk=auction.pk).first()
            if not current_auction or not current_auction.configurable:
                raise ValidationError("The auction is no longer editable.")
            for field in CONFIG_FIELDS:
                setattr(current_auction, field, getattr(auction, field))
            auction = current_auction
            auction.current_price = auction.starting_price
        auction.save()
