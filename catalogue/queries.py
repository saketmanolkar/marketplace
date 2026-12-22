"""Read-only catalogue queries shared by the grid and individual product pages."""

from django.db.models import Case, Count, Exists, F, OuterRef, Q, Subquery, When
from django.db.models.functions import Coalesce
from django.utils import timezone

from auctions.models import ONGOING, Auction, AuctionStatus, Bid
from orders.services import available_units_for_sale, buy_now_is_open

from .models import AUCTION_TYPES, CategoryName, ListingType, Product


def products_with_stock(rounds):
    """Select one round per auction listing and count sellable units independently."""
    # Joining units, auction history and bids would multiply rows and inflate stock.
    # Checkout starts with ProductUnit.objects.available() (unsold and unreserved), then
    # protects paid units even if a manual stock edit reset their sold flag.
    stock = (
        available_units_for_sale()
        .filter(product_id=OuterRef("pk"))
        .values("product_id")
        .annotate(quantity=Count("pk"))
        .values("quantity")
    )
    return Product.objects.select_related("category").annotate(
        available_quantity=Coalesce(Subquery(stock), 0),
        # A listing converted back to fixed price must leave old rounds behind.
        selected_auction_id=Case(
            When(listing_type__in=AUCTION_TYPES, then=Subquery(rounds.values("pk")[:1]))
        ),
    )


def detail_products():
    """Keep closed products addressable, preferring an ongoing round over history."""
    rounds = (
        Auction.objects.filter(product_unit__product_id=OuterRef("pk"))
        .annotate(ongoing=Q(status__in=ONGOING))
        .order_by("-ongoing", "-created_at", "-pk")
    )
    return products_with_stock(rounds)


def marketplace_products(*, now, sort, search="", category=None):
    """Filter and order in PostgreSQL before DRF counts and slices the result."""
    # A scheduled round can be advertised before bidding opens. Never wait for
    # the worker to hide a missed deadline. Each auction listing has one unit
    # and PostgreSQL allows at most one ongoing round on that unit.
    rounds = Auction.objects.filter(
        product_unit__product_id=OuterRef("pk"),
        status__in=(AuctionStatus.SCHEDULED, AuctionStatus.ACTIVE),
        end_time__gt=now,
    )
    # EXISTS can stop on the first sellable unit, including for the paginator's
    # total count. We only need the full quantity for products on the page.
    products = (
        products_with_stock(rounds)
        .defer("description", "specifications", "tags", "updated_at")
        .filter(Exists(available_units_for_sale().filter(product_id=OuterRef("pk"))))
        .filter(Q(listing_type=ListingType.FIXED_PRICE) | Exists(rounds))
    )
    if search:
        # The database stores codes such as STRING. Also match the full label
        # visitors see, including searches spanning both words of the label.
        keyword = search.casefold()
        codes = [code for code, label in CategoryName.choices if keyword in label.casefold()]
        products = products.filter(
            Q(name__icontains=search)
            | Q(description__icontains=search)
            | Q(tags__icontains=search)
            | Q(category__name__icontains=search)
            | Q(category__name__in=codes)
        )
    if category is not None:
        products = products.filter(category_id=category)

    if sort in ("price", "-price"):
        # Product.price is the immediate purchase amount. Both auction types
        # compete on current_price, initially the opening price until a bid lands.
        display_price = Case(
            When(listing_type=ListingType.FIXED_PRICE, then=F("price")),
            default=Subquery(rounds.values("current_price")[:1]),
        )
        if sort == "price":
            return products.order_by(display_price.asc(nulls_last=True), "pk")
        return products.order_by(display_price.desc(nulls_last=True), "pk")

    if sort == "ending_soon":
        # Only open rounds have a sort key. Reading end_time on each request
        # includes any extension committed by the anti-sniping service.
        active = rounds.filter(status=AuctionStatus.ACTIVE, start_time__lte=now)
        deadline = Subquery(active.values("end_time")[:1])
        return products.order_by(deadline.asc(nulls_last=True), "pk")

    # Break creation-time ties as well, so page boundaries are repeatable.
    return products.order_by("-created_at", "-pk")


def with_bid_amounts(queryset):
    """Read the highest and latest accepted amounts without materializing history."""
    bids = Bid.objects.filter(auction_id=OuterRef("pk"))
    # Each subquery follows a Bid index and reads one amount. A first bid can
    # equal the opening price, so only an actual Bid row establishes current_bid.
    return queryset.annotate(
        highest_bid=Subquery(bids.order_by("-amount", "pk").values("amount")[:1]),
        latest_bid=Subquery(bids.order_by("-created_at", "-pk").values("amount")[:1]),
    )


def set_auction_eligibility(auction, product, in_stock, now):
    """Apply the same read-only eligibility flags to catalogue and auction responses."""
    # Preserve the worker's stored status. Flag overdue rounds without
    # predicting the winner or performing a lifecycle transition on GET.
    auction.is_expired = (
        auction.status in (AuctionStatus.SCHEDULED, AuctionStatus.ACTIVE)
        and now >= auction.end_time
    )
    # Bidding rejects inconsistent imported history even during a live round.
    if auction.highest_bid is None:
        consistent = auction.current_price == auction.starting_price
    else:
        consistent = auction.highest_bid == auction.latest_bid == auction.current_price
    auction.can_bid = (
        in_stock and consistent and product.listing_type in AUCTION_TYPES
        and auction.status == AuctionStatus.ACTIVE
        and auction.start_time <= now < auction.end_time
    )
    auction.can_buy_now = in_stock and buy_now_is_open(product, auction, now)


def load_auctions(products, now):
    """Fetch just the selected rounds for one page or detail in one extra query."""
    ids = [product.selected_auction_id for product in products if product.selected_auction_id]
    rounds = Auction.objects.only(
        "id", "status", "starting_price", "reserve_price", "current_price", "minimum_increment",
        "start_time", "end_time",
    )
    auctions = with_bid_amounts(rounds).in_bulk(ids)
    for product in products:
        auction = auctions.get(product.selected_auction_id)
        product.auction = auction
        in_stock = product.available_quantity > 0
        product.can_purchase = in_stock and product.listing_type == ListingType.FIXED_PRICE
        if auction is None:
            continue

        set_auction_eligibility(auction, product, in_stock, now)
        product.can_purchase = auction.can_buy_now


def auction_state(auction_id, *, viewer_id=None):
    """Read one round, its stock and bid history summary in one PostgreSQL snapshot."""
    # Compare the reserve in the same snapshot as the accepted bids.
    rounds = Auction.objects.select_related("product_unit__product").only(
        "id", "status", "starting_price", "reserve_price", "current_price", "minimum_increment",
        "start_time", "end_time", "winner_id", "product_unit__product__listing_type",
        "product_unit__product__price",
    )
    stock = available_units_for_sale().filter(pk=OuterRef("product_unit_id"))
    if viewer_id is not None:
        rounds = rounds.annotate(viewer_bids=Count("bids", filter=Q(bids__bidder_id=viewer_id)))
    auction = with_bid_amounts(rounds).annotate(
        in_stock=Exists(stock), bid_count=Count("bids"),
    ).get(pk=auction_id)
    # Only the worker awards a win. A Buy Now sale has no auction winner.
    auction.viewer_result = None
    if (viewer_id is not None and auction.winner_id is not None
            and auction.status in (AuctionStatus.AWAITING_PAYMENT, AuctionStatus.SOLD)):
        if auction.winner_id == viewer_id:
            auction.viewer_result = "WON"
        elif auction.viewer_bids:
            auction.viewer_result = "LOST"
    product = auction.product_unit.product
    auction.server_time = timezone.now()
    set_auction_eligibility(auction, product, auction.in_stock, auction.server_time)
    return auction
