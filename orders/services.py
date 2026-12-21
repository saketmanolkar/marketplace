"""Cart and purchase operations for store customers."""

# Keep money exact and compare auction deadlines using Django's timezone-aware clock.
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count
from django.utils import timezone

from auctions.models import Auction, AuctionStatus
# Winner payments need the same locked listing as bidding and closure.
from auctions.services import _lock_listing
from catalogue.models import ListingType, Product, ProductUnit

from .models import Cart, CartItem, Order, OrderItem, OrderStatus, PaymentStatus, PurchaseType
from .payments import process_mock_payment


def _lock_customer(user):
    User = get_user_model()
    if not getattr(user, "is_authenticated", False):
        raise ValidationError("Sign in to shop.", code="authentication_required")
    if not isinstance(user, User) or user._state.adding or user.pk is None:
        raise ValidationError("A saved account is required.", code="invalid_customer")

    # Serialize even the first cart creation. NO KEY UPDATE still allows a bid
    # or the auction worker to reference this customer through a foreign key.
    try:
        customer = User.objects.select_for_update(no_key=True).get(pk=user.pk)
    except User.DoesNotExist as error:
        raise ValidationError("Account no longer exists.", code="invalid_customer") from error
    if not customer.is_active:
        raise ValidationError("This account is inactive.", code="inactive_customer")
    if customer.is_staff or customer.is_superuser:
        raise ValidationError("Store administrators cannot shop.", code="admin_customer")
    return customer


@transaction.atomic
def get_or_create_cart(*, user):
    # In a calling service these locks last until its outer transaction finishes.
    customer = _lock_customer(user)
    cart, _ = Cart.objects.select_for_update().get_or_create(user=customer)
    return cart


def _check_id(value, name):
    # Django would otherwise convert True or a fractional ID to an existing key.
    if isinstance(value, str) and len(value) <= 19 and value.isdecimal():
        value = int(value)
    if type(value) is not int or not 0 < value < 2**63:
        raise ValidationError(f"{name.title()} not found.", code=f"{name}_not_found")


def _check_quantity(quantity):
    # bool is a subclass of int, but True is not a valid quantity.
    if type(quantity) is not int or quantity < 1:
        raise ValidationError("Enter a positive whole quantity.", code="invalid_quantity")


def available_units_for_sale():
    """Share the same stock queryset between public browsing and locked checkout."""
    # A manual stock correction must never put a paid instrument back on sale.
    return ProductUnit.objects.available().exclude(
        order_items__order__payment_status=PaymentStatus.PAID
    )


def buy_now_is_open(product, auction, now):
    """Check the hybrid purchase window and price ceiling independently of stock."""
    return (
        product.listing_type == ListingType.AUCTION_BUY_NOW
        and auction is not None
        and auction.status == AuctionStatus.ACTIVE
        and auction.start_time <= now < auction.end_time
        and auction.current_price < product.price
    )


def _check_listing(product, quantity, available, auction, now):
    """Share the same purchase rules between cart edits, summaries and checkout."""
    _check_quantity(quantity)
    if product.listing_type == ListingType.AUCTION:
        raise ValidationError("This listing only accepts bids.", code="auction_only")
    if product.listing_type == ListingType.AUCTION_BUY_NOW:
        if quantity != 1:
            raise ValidationError("Buy Now allows one instrument.", code="buy_now_quantity")
        if not buy_now_is_open(product, auction, now):
            raise ValidationError("Buy Now is unavailable.", code="buy_now_unavailable")
    if available < quantity:
        raise ValidationError("Insufficient available stock.", code="insufficient_stock")


def _cart_item(cart, item_id):
    _check_id(item_id, "item")
    try:
        return cart.items.select_for_update().get(pk=item_id)
    except CartItem.DoesNotExist as error:
        raise ValidationError("Cart item not found.", code="item_not_found") from error


def _save_item(cart, product_id, quantity, item=None):
    # Product is the first listing lock used by inventory changes, bids and closure.
    # No unit is allocated to the cart, even temporarily.
    try:
        product = Product.objects.select_for_update().get(pk=product_id)
    except Product.DoesNotExist as error:
        raise ValidationError("Product not found.", code="product_not_found") from error
    auction = None
    if product.listing_type == ListingType.AUCTION_BUY_NOW:
        auction = product.ongoing_auction()
    available = available_units_for_sale().filter(product=product).count()
    _check_listing(product, quantity, available, auction, timezone.now())
    if item is None:
        item = CartItem(cart=cart, product=product)
    item.quantity = quantity
    item.save()
    cart.save(update_fields=["updated_at"])
    return item


@transaction.atomic
def add_to_cart(*, user, product_id, quantity=1):
    _check_id(product_id, "product")
    _check_quantity(quantity)
    cart = get_or_create_cart(user=user)
    item = cart.items.select_for_update().filter(product_id=product_id).first()
    if item:
        quantity += item.quantity
    return _save_item(cart, product_id, quantity, item)


@transaction.atomic
def update_cart_item(*, user, cart_item_id, quantity):
    cart = get_or_create_cart(user=user)
    item = _cart_item(cart, cart_item_id)
    return _save_item(cart, item.product_id, quantity, item)


@transaction.atomic
def remove_from_cart(*, user, cart_item_id):
    cart = get_or_create_cart(user=user)
    # Stale listings can still be removed without checking their sale conditions.
    _cart_item(cart, cart_item_id).delete()
    cart.save(update_fields=["updated_at"])


@transaction.atomic
def clear_cart(*, user):
    cart = get_or_create_cart(user=user)
    deleted, _ = cart.items.all().delete()
    if deleted:
        cart.save(update_fields=["updated_at"])


@transaction.atomic
def get_cart_summary(*, user):
    """Return current prices and availability. Checkout rechecks them under lock."""
    cart = get_or_create_cart(user=user)
    items = list(cart.items.select_related("product").order_by("pk"))
    ids = [item.product_id for item in items]
    # Fetch counts and rounds in batches instead of querying once per cart line.
    stock = dict(
        available_units_for_sale()
        .filter(product_id__in=ids)
        .values_list("product_id")
        .annotate(count=Count("pk"))
    )
    auctions = {
        auction.product_unit.product_id: auction
        for auction in Auction.objects.select_related("product_unit").filter(
            product_unit__product_id__in=ids, status=AuctionStatus.ACTIVE
        )
    }
    now = timezone.now()
    lines = []
    total = Decimal("0.00")
    for item in items:
        product = item.product
        available = stock.get(product.pk, 0)
        reason = None
        try:
            _check_listing(product, item.quantity, available, auctions.get(product.pk), now)
        except ValidationError as error:
            reason = error.code
        # A listing converted to auction-only no longer has a purchase price.
        subtotal = None if product.price is None else product.price * item.quantity
        if subtotal is not None:
            total += subtotal
        lines.append({
            "cart_item_id": item.pk,
            "product_id": product.pk,
            "name": product.name,
            "image": product.image.url if product.image else None,
            "listing_type": product.listing_type,
            "unit_price": product.price,
            "quantity": item.quantity,
            "available_units": available,
            "is_available": available > 0,
            "can_checkout": reason is None,
            "reason": reason,
            "subtotal": subtotal,
        })
    return {
        "cart_id": cart.pk,
        "updated_at": cart.updated_at,
        "items": lines,
        "total_quantity": sum(item.quantity for item in items),
        "total_amount": total,
        "can_checkout": bool(lines) and all(line["can_checkout"] for line in lines),
    }


def _cart_purchases(items):
    """Lock all products first, then their selected units, then active auctions."""
    # Both customers lock the same products in the same order, even if their
    # carts were filled in opposite orders. No joined rows are locked implicitly.
    products = {
        product.pk: product
        for product in (
            Product.objects.select_for_update()
            .filter(pk__in=[item.product_id for item in items])
            .order_by("pk")
        )
    }
    if len(products) != len(items):
        raise ValidationError("A listing is missing.", code="product_not_found")

    units = {}
    buy_now_ids = []
    for item in items:
        _check_quantity(item.quantity)
        product = products[item.product_id]
        selected = list(
            available_units_for_sale().select_for_update()
            .filter(product=product).order_by("pk")[:item.quantity]
        )
        units[product.pk] = selected
        if product.listing_type == ListingType.AUCTION_BUY_NOW:
            buy_now_ids.extend(unit.pk for unit in selected)

    auctions = {
        auction.product_unit_id: auction
        for auction in (
            Auction.objects.select_for_update()
            .filter(product_unit_id__in=buy_now_ids, status=AuctionStatus.ACTIVE)
            .order_by("pk")
        )
    }
    # A checkout may have waited behind another purchase, bid or auction worker.
    now = timezone.now()
    purchases = []
    for item in items:
        product = products[item.product_id]
        selected = units[product.pk]
        auction = auctions.get(selected[0].pk) if selected else None
        _check_listing(product, item.quantity, len(selected), auction, now)
        kind = PurchaseType.BUY_NOW if auction else PurchaseType.FIXED_PRICE
        for unit in selected:
            purchases.append(OrderItem(
                product_unit=unit, auction=auction, purchase_price=product.price, purchase_type=kind
            ))
    return purchases


def _pay_for_items(customer, purchases, outcome):
    """Called inside the checkout or winner transaction with the inventory locked."""
    total = sum((item.purchase_price for item in purchases), Decimal("0.00"))
    order = Order.objects.create(user=customer, total_amount=total)
    for item in purchases:
        item.order = order
        item.save()  # Validate the unit, purchase type and any auction winner.

    # Large carts can take time to validate. Check the deadline again before payment.
    now = timezone.now()
    if any(
        item.purchase_type == PurchaseType.BUY_NOW and now >= item.auction.end_time
        for item in purchases
    ):
        raise ValidationError("Buy Now has expired.", code="buy_now_unavailable")

    # Only this immediate, local mock is safe while database locks are held.
    result = process_mock_payment(amount=order.total_amount, outcome=outcome)
    if result == PaymentStatus.FAILED:
        # A decline is a completed attempt. Returning normally keeps its history.
        order.status = OrderStatus.CANCELLED
        order.payment_status = PaymentStatus.FAILED
        order.save()
        return order
    if result != PaymentStatus.PAID:
        raise ValueError("Unexpected payment result.")

    order.status = OrderStatus.CONFIRMED
    order.payment_status = PaymentStatus.PAID
    order.paid_at = timezone.now()
    order.save()
    for item in purchases:
        if item.auction_id:
            # ProductUnit.clean forbids a sale during an ongoing auction.
            # Preserve the competitive winner and leave Buy Now's winner empty.
            item.auction.status = AuctionStatus.SOLD
            item.auction.save(update_fields=["status", "updated_at"])
        item.product_unit.sold = True
        item.product_unit.save(update_fields=["sold"])
    return order


@transaction.atomic
def checkout_cart(*, user, outcome, expected_updated_at=None):
    """Purchase the whole cart. Pass its summary timestamp to reject a stale submission."""
    cart = get_or_create_cart(user=user)
    if expected_updated_at is not None and expected_updated_at != cart.updated_at:
        raise ValidationError("The cart has changed. Review it again.", code="cart_changed")

    items = list(cart.items.select_for_update().order_by("product_id"))
    if not items:
        raise ValidationError("Your cart is empty.", code="empty_cart")
    purchases = _cart_purchases(items)
    order = _pay_for_items(cart.user, purchases, outcome)
    if order.payment_status == PaymentStatus.PAID:
        cart.items.filter(pk__in=[item.pk for item in items]).delete()
        cart.save(update_fields=["updated_at"])
    return order


@transaction.atomic
def pay_for_won_auction(*, user, auction_id, outcome):
    """Pay for the winner's reserved instrument without touching a shopping cart."""
    customer = _lock_customer(user)
    _check_id(auction_id, "auction")
    # The reserved unit is deliberately absent from public available stock.
    _, unit, auction = _lock_listing(auction_id)
    if auction.status != AuctionStatus.AWAITING_PAYMENT:
        raise ValidationError("This auction is not awaiting payment.", code="not_awaiting_payment")
    if auction.winner_id != customer.pk:
        raise ValidationError("Only the winner can pay.", code="not_winner")
    if unit.sold or unit.order_items.filter(order__payment_status=PaymentStatus.PAID).exists():
        raise ValidationError("This instrument has already been sold.", code="unit_sold")

    purchase = OrderItem(
        product_unit=unit, auction=auction, purchase_price=auction.current_price,
        purchase_type=PurchaseType.AUCTION_WIN,
    )
    return _pay_for_items(customer, [purchase], outcome)
