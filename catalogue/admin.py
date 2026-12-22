# Admin messages and redirects send staff back to the form after a conflicting update.
from django.contrib import admin, messages
# Keep permission failures separate from correctable inventory conflicts.
from django.core.exceptions import PermissionDenied, ValidationError
# Count with Q filters computes sold and available stock in the listing query.
from django.db.models import Count, Q
from django.shortcuts import redirect

# Keep the admin fieldset in sync with the terms accepted by the auction service.
from auctions.models import CONFIG_FIELDS, Auction

# The form validates input and the service saves the related records in one transaction.
from .forms import ProductAdminForm
from .models import AUCTION_TYPES, Category, ListingType, Product, ProductUnit
from .services import delete_products, deletion_blocker, save_product_with_stock


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "id")
    ordering = ("name",)

    # The four choices are maintained by data migrations.
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    form = ProductAdminForm
    list_display = (
        "name",
        "id",
        "category",
        "listing_type",
        "price",
        "total_units",
        "sold_units",
        "stock",
        "updated_at",
    )
    list_filter = ("category", "listing_type")
    search_fields = ("name", "tags")
    list_select_related = ("category",)
    readonly_fields = ("total_units", "sold_units", "stock", "created_at", "updated_at")

    def has_delete_permission(self, request, obj=None):
        return super().has_delete_permission(request, obj) and request.user.has_perm(
            "catalogue.delete_productunit"
        )

    def get_deleted_objects(self, objs, request):
        # Standalone unit/auction deletion stays disabled. Preview the same related
        # records removed by delete_products, including unbid auction rounds.
        products = list(objs)
        ids = [p.pk for p in products]
        reason = deletion_blocker(request.user, ids)
        counts = {
            "Products": len(ids),
            "Product units": ProductUnit.objects.filter(product_id__in=ids).count(),
            "Auctions": Auction.objects.filter(product_unit__product_id__in=ids).count(),
            "Cart items": Product.objects.filter(pk__in=ids, cart_items__isnull=False).count(),
        }
        return [str(p) for p in products], counts, set(), [reason] if reason else []

    def delete_model(self, request, obj):
        delete_products(request.user, [obj.pk])

    def delete_queryset(self, request, queryset):
        delete_products(request.user, [p.pk for p in queryset])

    def delete_view(self, request, object_id, extra_context=None):
        try:
            return super().delete_view(request, object_id, extra_context)
        except ValidationError as error:
            self.message_user(request, " ".join(error.messages), messages.ERROR)
            return redirect(request.path)

    def changelist_view(self, request, extra_context=None):
        try:
            return super().changelist_view(request, extra_context)
        except ValidationError as error:
            self.message_user(request, " ".join(error.messages), messages.ERROR)
            return redirect(request.path)

    def has_add_permission(self, request):
        # Creating a product always creates at least one physical unit.
        return super().has_add_permission(request) and request.user.has_perm(
            "catalogue.add_productunit"
        )

    # Starting a new round requires add permission. Editing an existing round requires change.
    def can_configure_auction(self, request, obj):
        if obj is not None and not self.has_change_permission(request, obj):
            return False
        if obj is not None and obj.listing_type in AUCTION_TYPES and obj.ongoing_auction():
            return request.user.has_perm("auctions.change_auction")
        return request.user.has_perm("auctions.add_auction")

    def get_fieldsets(self, request, obj=None):
        inventory = ["initial_quantity"]
        if obj is not None:
            inventory = ["total_units", "sold_units", "stock"]
            if (
                obj.listing_type == ListingType.FIXED_PRICE
                and self.has_change_permission(request, obj)
                and request.user.has_perm("catalogue.add_productunit")
            ):
                inventory.append("add_stock")
        # View-only staff inspect auction records through the separate Auction admin.
        terms = []
        if self.can_configure_auction(request, obj):
            terms.append(("Auction configuration", {
                "fields": CONFIG_FIELDS,
                "classes": ("auction-terms",),
            }))
        return (
            ("Product information", {"fields": ("category", "name", "description", "specifications", "tags")}),
            ("Pricing and listing information", {"fields": ("listing_type", "price")}),
            *terms,
            ("Product image", {"fields": ("image",)}),
            ("Inventory management", {"fields": inventory}),
            ("Timestamps", {"fields": ("created_at", "updated_at")}),
        )

    def save_model(self, request, obj, form, change):
        # Recheck permissions at save time before the product form changes related tables.
        if form.units_to_create and not request.user.has_perm("catalogue.add_productunit"):
            raise PermissionDenied
        if form.auction:
            permission = "add" if form.auction._state.adding else "change"
            if not request.user.has_perm(f"auctions.{permission}_auction"):
                raise PermissionDenied
        save_product_with_stock(obj, form.units_to_create, auction=form.auction)

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        try:
            return super().changeform_view(request, object_id, form_url, extra_context)
        except ValidationError as error:
            # A concurrent stock update may invalidate a conversion after form validation.
            self.message_user(request, " ".join(error.messages), messages.ERROR)
            return redirect(request.path)

    def get_queryset(self, request):
        # Calculate all three counts in one query, regardless of the number of listings.
        return super().get_queryset(request).annotate(
            unit_count=Count("units"),
            sold_count=Count("units", filter=Q(units__sold=True)),
            # A unit awaiting payment is still unsold but unavailable to other customers.
            available_count=Count("units", filter=Q(units__in=ProductUnit.objects.available())),
        )

    @admin.display(description="Total units", ordering="unit_count")
    def total_units(self, obj):
        return obj.unit_count

    @admin.display(description="Sold units", ordering="sold_count")
    def sold_units(self, obj):
        return obj.sold_count

    @admin.display(description="Available units", ordering="available_count")
    def stock(self, obj):
        return obj.available_count


@admin.register(ProductUnit)
class ProductUnitAdmin(admin.ModelAdmin):
    list_display = ("id", "listing", "sold")
    fields = ("listing", "sold")
    readonly_fields = ("listing",)
    list_filter = ("sold", "product__category")
    search_fields = ("product__name",)
    list_select_related = ("product",)

    @admin.display(description="Product", ordering="product__name")
    def listing(self, obj):
        return f"{obj.product.name} (#{obj.product_id})"

    # Stock enters through the product form. Units stay attached to that listing.
    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
