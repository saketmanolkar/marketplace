"""Session-protected inventory endpoints for the store dashboard."""
import json

from django.core.exceptions import ValidationError as FormError
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView

from auctions.models import CONFIG_FIELDS, ONGOING, Auction
from orders.services import available_units_for_sale

from .forms import ProductAdminForm, StockQuantityField
from .models import AUCTION_TYPES, Category, ListingType, Product
from .services import save_product_with_stock, stock_limit

FIELDS = ("name", "category", "description", "specifications", "price", "listing_type")


def require(user, *permissions):
    if not user.has_perms(permissions):
        raise PermissionDenied()


def can_configure(user, auction):
    return user.has_perm("auctions.change_auction" if auction else "auctions.add_auction")


def product_data(user, product, auction):
    editable = user.has_perm("catalogue.change_product")
    configure = editable and can_configure(user, auction)
    return {
        "id": product.pk, "name": product.name, "description": product.description,
        "category": product.category_id, "specifications": product.specifications,
        "listing_type": product.listing_type,
        "price": str(product.price) if product.price is not None else None,
        "image": product.image.url if product.image else None,
        "total": product.total, "available": product.available, "sold": product.sold_count,
        "can_configure": configure,
        "auction_status": auction.status if auction else None,
        "locked": bool(auction and not auction.configurable),
        # Reserve prices are only for staff who can manage this auction.
        "terms": {key: str(getattr(auction, key)) for key in CONFIG_FIELDS}
        if auction and configure else None,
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
    if auction and terms_sent:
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
        products = Product.objects.annotate(
            total=Count("units"), sold_count=Count("units", filter=Q(units__sold=True)),
            available=Count("units", filter=Q(units__in=available_units_for_sale())),
        ).order_by("-updated_at", "-pk")
        rounds = {a.product_unit.product_id: a for a in
                  Auction.objects.filter(status__in=ONGOING).select_related("product_unit")}
        return Response({
            "products": [product_data(user, p, rounds.get(p.pk)) for p in products],
            "categories": [{"id": c.pk, "name": str(c)} for c in Category.objects.order_by("pk")],
            "can_create": user.has_perms(["catalogue.add_product", "catalogue.add_productunit"]),
            "can_edit": user.has_perm("catalogue.change_product"),
            "can_stock": user.has_perms(["catalogue.change_product", "catalogue.add_productunit"]),
            "can_schedule": user.has_perm("auctions.add_auction"),
            "stock_limit": stock_limit(),
        })

    @transaction.atomic
    def post(self, request):
        require(request.user, "catalogue.add_product", "catalogue.add_productunit")
        return save_listing(request)


class ProductEditView(InventoryView):
    @transaction.atomic
    def patch(self, request, pk):
        require(request.user, "catalogue.change_product")
        product = get_object_or_404(Product.objects.select_for_update(), pk=pk)
        return save_listing(request, product)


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
