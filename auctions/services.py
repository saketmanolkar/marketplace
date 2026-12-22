# Log skipped auctions, measure extensions with timedelta and compare exact decimal prices.
import logging
from datetime import timedelta
from decimal import Decimal

# Django supplies the configured account model, validation errors and atomic writes.
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
# Q combines the start and end conditions. Both use timezone-aware timestamps.
from django.db.models import Q
from django.utils import timezone

# A bid targets a round on one physical unit of an auction listing.
from catalogue.models import AUCTION_TYPES, Product, ProductUnit

from .models import Auction, AuctionStatus, Bid

# A valid bid in the last two minutes adds two minutes to the existing deadline.
ANTI_SNIPING_WINDOW = timedelta(minutes=2)
logger = logging.getLogger(__name__)


def _clean_amount(amount):
    # Decimal accepts floats, booleans and underscores. Do not accept those as money.
    if (
        isinstance(amount, bool)
        or not isinstance(amount, (Decimal, int, str))
        or (isinstance(amount, str) and "_" in amount)
    ):
        raise ValidationError("Enter a decimal bid amount.", code="invalid_amount")
    try:
        # Use the model's exact limits without rounding the input.
        return Bid._meta.get_field("amount").clean(amount, None)
    except ValidationError as error:
        raise ValidationError(
            "Enter a positive amount with at most two decimal places within the supported range.",
            code="invalid_amount",
        ) from error


# Call inside an atomic block so all three locks last until the caller commits.
def _lock_listing(auction_id):
    # The first read only locates the rows. Lock them in the catalogue's order,
    # checking both foreign keys again in case the relationship changed while waiting.
    try:
        product_id, unit_id = Auction.objects.values_list(
            "product_unit__product_id", "product_unit_id"
        ).get(pk=auction_id)
        product = Product.objects.select_for_update().get(pk=product_id)
        unit = ProductUnit.objects.select_for_update().get(pk=unit_id, product_id=product.pk)
        auction = Auction.objects.select_for_update().get(pk=auction_id, product_unit_id=unit.pk)
    except (Auction.DoesNotExist, ProductUnit.DoesNotExist, Product.DoesNotExist) as error:
        raise ValidationError("Auction not found.", code="auction_not_found") from error
    return product, unit, auction


def minimum_bid_amount(auction, *, has_bids):
    """The first bid can equal the opening price. Later bids must add the increment."""
    if has_bids:
        return auction.current_price + auction.minimum_increment
    return auction.starting_price


# Read history under the auction lock so a waiting bidder sees the last committed price.
def _validate_price(auction, amount):
    # A first bid may equal the starting price, so the price alone cannot identify it.
    has_bids = auction.bids.exists()
    minimum = minimum_bid_amount(auction, has_bids=has_bids)
    code = "below_starting_price"
    if has_bids:
        # Both lookups use existing indexes. Direct Bid inserts can leave a stale price.
        amounts = auction.bids.values_list("amount", flat=True)
        highest = amounts.order_by("-amount", "id").first()
        latest = amounts.order_by("-created_at", "-id").first()
        consistent = highest == latest == auction.current_price
        code = "below_minimum_bid"
    else:
        consistent = auction.current_price == auction.starting_price

    if not consistent:
        raise ValidationError(
            "The auction price does not match its bid history.", code="inconsistent_price"
        )
    if amount < minimum:
        raise ValidationError(
            "The minimum acceptable bid is %(minimum)s.", code=code, params={"minimum": minimum}
        )


@transaction.atomic
def place_bid(*, auction_id, bidder, amount):
    """Commit the bid, price and any deadline extension together."""
    User = get_user_model()
    if not getattr(bidder, "is_authenticated", False):
        raise ValidationError("Sign in to place a bid.", code="authentication_required")
    if not isinstance(bidder, User) or bidder._state.adding or bidder.pk is None:
        raise ValidationError("A saved customer account is required.", code="invalid_bidder")
    if isinstance(auction_id, bool) or not (
        isinstance(auction_id, int) or isinstance(auction_id, str) and auction_id.isdecimal()
    ):
        raise ValidationError("Auction not found.", code="auction_not_found")

    # Reject malformed amounts before blocking other bidders on the same listing.
    amount = _clean_amount(amount)
    product, unit, auction = _lock_listing(auction_id)

    # A customer may have been deactivated or promoted while waiting for the locks.
    try:
        customer = User.objects.get(pk=bidder.pk)
    except User.DoesNotExist as error:
        raise ValidationError(
            "The bidder account no longer exists.", code="invalid_bidder"
        ) from error
    if not customer.is_active:
        raise ValidationError("This account is inactive.", code="inactive_bidder")
    if customer.is_staff or customer.is_superuser:
        raise ValidationError("Store administrators cannot bid.", code="admin_bidder")

    if auction.status != AuctionStatus.ACTIVE:
        raise ValidationError("This auction is not active.", code="auction_not_active")
    if product.listing_type not in AUCTION_TYPES:
        raise ValidationError("This listing does not accept bids.", code="invalid_listing_type")
    if unit.sold:
        raise ValidationError("This instrument has already been sold.", code="unit_sold")

    # Check the clock after waiting for locks. The bidding window excludes the end time.
    now = timezone.now()
    if now < auction.start_time:
        raise ValidationError("This auction has not started.", code="auction_not_started")
    if now >= auction.end_time:
        raise ValidationError("This auction has ended.", code="auction_expired")

    _validate_price(auction, amount)
    # Bid.save records history only. The service keeps that record and the price in sync.
    bid = Bid.objects.create(auction=auction, bidder=customer, amount=amount)
    auction.current_price = amount
    auction.save(update_fields=["current_price", "updated_at"])
    if auction.end_time - now <= ANTI_SNIPING_WINDOW:
        # The model deliberately blocks manual edits to live auction terms.
        # Only this accepted bid may extend the locked deadline, never shorten it.
        auction.end_time += ANTI_SNIPING_WINDOW
        Auction.objects.filter(pk=auction.pk).update(end_time=auction.end_time)
    return bid


@transaction.atomic
def advance_auction(auction_id):
    """Apply at most one due transition and return the new status, or None."""
    _, _, auction = _lock_listing(auction_id)
    if auction.status not in (AuctionStatus.SCHEDULED, AuctionStatus.ACTIVE):
        return None

    # The scan may be stale after waiting for another worker or a late bid.
    now = timezone.now()
    # Check expiry first so a missed auction closes without briefly accepting bids.
    if now >= auction.end_time:
        # Use the actual highest bid. A tie in imported history favors the first bid.
        highest = auction.bids.order_by("-amount", "id").first()
        auction.winner_id = None
        auction.status = AuctionStatus.UNSOLD
        if highest and highest.amount >= auction.reserve_price:
            auction.winner_id = highest.bidder_id
            auction.current_price = highest.amount
            # This status reserves the unsold unit until payment is handled.
            auction.status = AuctionStatus.AWAITING_PAYMENT
        auction.save(update_fields=["status", "winner", "current_price", "updated_at"])
    elif auction.status == AuctionStatus.SCHEDULED and now >= auction.start_time:
        auction.status = AuctionStatus.ACTIVE
        auction.save(update_fields=["status", "updated_at"])
    else:
        return None
    return auction.status


def process_due_auctions():
    """Scan only candidate IDs. Each auction gets its own short transaction."""
    now = timezone.now()
    due = Auction.objects.filter(
        Q(status=AuctionStatus.SCHEDULED, start_time__lte=now)
        | Q(status=AuctionStatus.ACTIVE, end_time__lte=now)
    ).values_list("pk", flat=True)
    changes = []
    # Stream IDs in batches without holding locks across the whole worker pass.
    for auction_id in due.iterator(chunk_size=200):
        try:
            status = advance_auction(auction_id)
        except ValidationError as error:
            # A bad or deleted record must not prevent other auctions from advancing.
            logger.error("Cannot advance auction #%s: %s", auction_id, error)
            continue
        if status is not None:
            changes.append((auction_id, status))
    return changes


@transaction.atomic
def place_bid_with_state(*, auction_id, bidder, amount):
    """Read the accepted price and deadline before releasing place_bid's locks."""
    # Catalogue queries depend on the checkout services, which import _lock_listing.
    from catalogue.queries import auction_state

    bid = place_bid(auction_id=auction_id, bidder=bidder, amount=amount)
    return bid, auction_state(auction_id)
