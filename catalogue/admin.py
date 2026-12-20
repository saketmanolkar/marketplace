from django.contrib import admin
from django.db.models import Count, Q

from .models import Category, Product, ProductUnit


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
    list_display = (
        "name",
        "id",
        "seller",
        "category",
        "listing_type",
        "price",
        "stock",
        "updated_at",
    )
    list_filter = ("category", "listing_type")
    search_fields = ("name", "seller__username")
    list_select_related = ("seller", "category")
    readonly_fields = ("available_units", "created_at", "updated_at")

    def get_queryset(self, request):
        # Count unsold units for all displayed listings in one query.
        return super().get_queryset(request).annotate(
            unsold_count=Count("units", filter=Q(units__sold=False))
        )

    @admin.display(description="Available units", ordering="unsold_count")
    def stock(self, obj):
        return obj.unsold_count


@admin.register(ProductUnit)
class ProductUnitAdmin(admin.ModelAdmin):
    list_display = ("id", "product", "listing_id", "seller", "sold")
    list_filter = ("sold", "product__category")
    search_fields = ("product__name", "product__seller__username")
    list_select_related = ("product__seller",)

    @admin.display(description="Product ID", ordering="product_id")
    def listing_id(self, obj):
        return obj.product_id

    @admin.display(ordering="product__seller__username")
    def seller(self, obj):
        return obj.product.seller

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        field = super().formfield_for_foreignkey(db_field, request, **kwargs)
        if db_field.name == "product":
            # Identical instrument names can belong to different listings.
            field.queryset = field.queryset.select_related("seller")
            field.label_from_instance = lambda p: f"{p.name} (#{p.pk}, {p.seller})"
        return field
