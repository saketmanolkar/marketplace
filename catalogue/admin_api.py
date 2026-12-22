"""Session-protected inventory endpoints for the store dashboard."""
import json

from django.core.exceptions import ValidationError as FormError
from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView

from auctions.models import CONFIG_FIELDS, ONGOING, TIME_FIELDS, Auction, AuctionStatus, Bid

from .forms import ProductAdminForm, ScheduleForm, StockQuantityField
from .models import AUCTION_TYPES, Category, ListingType, Product
from .queries import detail_products
from .services import delete_products, save_product_with_stock, stock_limit

FIELDS = ("name", "category", "description", "specifications", "tags", "price", "listing_type")


def require(user, *permissions):
    if not user.has_perms(permissions):
        raise PermissionDenied()


def can_configure(user, auction):
    return user.has_perm("auctions.change_auction" if auction else "auctions.add_auction")


def product_data(user, product, auction):
    editable = user.has_perm("catalogue.change_product")
    ongoing = auction if auction and auction.status in ONGOING else None
    configure = editable and can_configure(user, ongoing)
    terms = None
    pending = False
    if ongoing and ongoing.status != AuctionStatus.AWAITING_PAYMENT:
        now = timezone.now()
        pending = now >= ongoing.end_time or (
            ongoing.status == AuctionStatus.SCHEDULED and now >= ongoing.start_time
        )
    if auction and configure and can_configure(user, auction):
        terms = {key: str(getattr(auction, key)) for key in CONFIG_FIELDS if key not in TIME_FIELDS}
        for key in TIME_FIELDS:
            terms[key] = timezone.localtime(getattr(auction, key)).isoformat()
    return {
        "id": product.pk, "name": product.name, "description": product.description,
        "category": product.category_id, "specifications": product.specifications, "tags": product.tags,
        "listing_type": product.listing_type,
        "price": str(product.price) if product.price is not None else None,
        "image": product.image.url if product.image else None,
        "total": product.total, "available": product.available_quantity, "sold": product.sold_count,
        "can_configure": configure,
        "auction_status": auction.status if auction else None,
        "transition_pending": pending,
        "auction_id": product.selected_auction_id,
        "locked": bool(ongoing and not ongoing.configurable),
        "can_reschedule": bool(auction and configure and not product.sold_count and (
            auction.status in (AuctionStatus.UNSOLD, AuctionStatus.CANCELLED) or auction.can_edit_times
        )),
        "terms": terms,
    }


def save_listing(request, product=None):
    creating = product is None
    data = request.data
    allowed = {*FIELDS, *CONFIG_FIELDS, "image"}
    if creating:
        allowed.add("initial_quantity")
    if not isinstance(data, dict) or set(data) - allowed:
        raise ValidationError("Unexpected product fields.")
    if "image" in data and "image" not in request.FILES:
        raise ValidationError({"image": ["Upload an image file."]})

    # Supply unchanged model fields for PATCH. Django retains an existing image
    # when the multipart request has no replacement file.
    values = {} if creating else {
        **{key: getattr(product, key) for key in FIELDS},
        "category": product.category_id,
        "specifications": json.dumps(product.specifications),
    }
    values.update({key: data[key] for key in data if key != "image"})
    # Multipart form fields arrive as JSON text. Preserve unmodified lists on PATCH.
    if "tags" in values and not isinstance(values["tags"], str):
        values["tags"] = json.dumps(values["tags"])
    if isinstance(values.get("specifications"), dict):
        values["specifications"] = json.dumps(values["specifications"])
    auction = product.ongoing_auction() if product else None
    terms_sent = bool(set(CONFIG_FIELDS).intersection(data))
    kind = values.get("listing_type")
    if not can_configure(request.user, auction):
        if terms_sent or (creating and kind in AUCTION_TYPES) or (
            product and (kind != product.listing_type or
                         (kind in AUCTION_TYPES and "price" in data))
        ):
            raise PermissionDenied()
    if auction and terms_sent and auction.configurable:
        for key in CONFIG_FIELDS:
            values.setdefault(key, getattr(auction, key))

    form = ProductAdminForm(data=values, files=request.FILES, instance=product)
    if not form.is_valid():
        raise ValidationError(dict(form.errors))
    listing = form.save(commit=False)
    save_product_with_stock(listing, form.units_to_create, auction=form.auction)
    return Response({"id": listing.pk}, status=201 if creating else 200)


@method_decorator(never_cache, name="dispatch")
class InventoryView(APIView):
    permission_classes = [IsAdminUser]
    parser_classes = [JSONParser, MultiPartParser]

    def handle_exception(self, exc):
        if isinstance(exc, FormError):
            exc = ValidationError(getattr(exc, "message_dict", exc.messages))
        return super().handle_exception(exc)


class ProductsView(InventoryView):
    def get(self, request):
        user = request.user
        if not (user.has_perm("catalogue.view_product") or user.has_perm("catalogue.change_product")):
            raise PermissionDenied()
        products = list(detail_products().annotate(
            total=Count("units"), sold_count=Count("units", filter=Q(units__sold=True)),
        ).order_by("-updated_at", "-pk"))
        rounds = Auction.objects.filter(pk__in=[p.selected_auction_id for p in products]).annotate(
            has_bids=Exists(Bid.objects.filter(auction_id=OuterRef("pk")))
        ).in_bulk()
        return Response({
            "products": [product_data(user, p, rounds.get(p.selected_auction_id)) for p in products],
            "categories": [{"id": c.pk, "name": str(c)} for c in Category.objects.order_by("pk")],
            "can_create": user.has_perms(["catalogue.add_product", "catalogue.add_productunit"]),
            "can_edit": user.has_perm("catalogue.change_product"),
            "can_delete": user.has_perms(["catalogue.delete_product", "catalogue.delete_productunit"]),
            "can_stock": user.has_perms(["catalogue.change_product", "catalogue.add_productunit"]),
            "can_schedule": user.has_perm("auctions.add_auction"),
            "stock_limit": stock_limit(),
        })

    @transaction.atomic
    def post(self, request):
        require(request.user, "catalogue.add_product", "catalogue.add_productunit")
        return save_listing(request)


class ProductEditView(InventoryView):
    def delete(self, request, pk):
        require(request.user, "catalogue.delete_product", "catalogue.delete_productunit")
        get_object_or_404(Product, pk=pk)
        delete_products(request.user, [pk])
        return Response(status=204)

    @transaction.atomic
    def patch(self, request, pk):
        require(request.user, "catalogue.change_product")
        product = get_object_or_404(Product.objects.select_for_update(), pk=pk)
        return save_listing(request, product)


class RescheduleView(InventoryView):
    @transaction.atomic
    def post(self, request, pk):
        require(request.user, "catalogue.change_product")
        if not isinstance(request.data, dict) or set(request.data) != {"auction_id", *TIME_FIELDS}:
            raise ValidationError("Supply the auction ID and both times.")
        form = ScheduleForm(request.data)
        if not form.is_valid():
            raise ValidationError(dict(form.errors))
        if form.cleaned_data["start_time"] <= timezone.now():
            raise ValidationError({"start_time": ["Choose a start time in the future."]})
        product = get_object_or_404(Product.objects.select_for_update(), pk=pk)
        if product.listing_type not in AUCTION_TYPES:
            raise ValidationError("This product is not an auction.")
        unit = product.units.select_for_update().first()
        if not unit or unit.sold:
            raise ValidationError("This instrument is unavailable.")
        auction = unit.auctions.select_for_update().order_by("-created_at", "-pk").first()
        if not auction or str(auction.pk) != str(request.data["auction_id"]):
            raise ValidationError("The auction has changed. Refresh the inventory.")
        if auction.status in (AuctionStatus.UNSOLD, AuctionStatus.CANCELLED):
            require(request.user, "auctions.add_auction")
            # Keep completed rounds and their bids intact.
            auction = Auction(product_unit=unit, starting_price=auction.starting_price,
                              reserve_price=auction.reserve_price, minimum_increment=auction.minimum_increment)
        else:
            require(request.user, "auctions.change_auction")
            if not auction.can_edit_times:
                raise ValidationError("This auction has bids or has ended. Refresh the inventory.")
        auction.start_time = form.cleaned_data["start_time"]
        auction.end_time = form.cleaned_data["end_time"]
        auction.status = AuctionStatus.SCHEDULED
        auction.save()
        return Response({"auction_id": auction.pk, "status": auction.status})


class StockView(InventoryView):
    @transaction.atomic
    def post(self, request, pk):
        require(request.user, "catalogue.change_product", "catalogue.add_productunit")
        if not isinstance(request.data, dict) or set(request.data) != {"quantity"}:
            raise ValidationError({"quantity": ["Supply only the number of units to add."]})
        quantity = StockQuantityField(min_value=1, max_value=stock_limit()).clean(request.data["quantity"])
        product = get_object_or_404(Product.objects.select_for_update(), pk=pk)
        save_product_with_stock(product, quantity)
        return Response({"id": pk, "added": quantity})
