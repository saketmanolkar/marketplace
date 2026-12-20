# Use Django admin inlines to display line items on the parent cart or order.
from django.contrib import admin

# Carts show requested quantities. Orders identify purchased units and recorded prices.
from .models import Cart, CartItem, Order, OrderItem


# Place this mixin before Django's admin classes so its permission methods take precedence.
class InspectionOnly:
    # Keep Django's view permission checks and block writes, including direct POSTs.
    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class CartItemInline(InspectionOnly, admin.TabularInline):
    model = CartItem
    fields = ("product", "quantity", "created_at", "updated_at")
    readonly_fields = fields
    extra = 0

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("product")


@admin.register(Cart)
class CartAdmin(InspectionOnly, admin.ModelAdmin):
    list_display = ("id", "user", "created_at", "updated_at")
    list_select_related = ("user",)
    search_fields = ("=id", "user__email", "user__username", "user__first_name", "user__last_name")
    ordering = ("-updated_at", "-pk")
    inlines = (CartItemInline,)


@admin.register(CartItem)
class CartItemAdmin(InspectionOnly, admin.ModelAdmin):
    list_display = ("id", "cart", "product", "quantity", "updated_at")
    list_select_related = ("cart", "product")
    search_fields = ("=cart__id", "cart__user__email", "product__name")
    list_filter = ("product__listing_type", "product__category", "created_at")


# Fetch the product names used by both unit and auction labels in the same query.
class OrderItemInline(InspectionOnly, admin.TabularInline):
    model = OrderItem
    fields = ("product_unit", "purchase_type", "auction", "purchase_price", "created_at")
    readonly_fields = fields
    extra = 0

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related("product_unit__product", "auction__product_unit__product")
        )


@admin.register(Order)
class OrderAdmin(InspectionOnly, admin.ModelAdmin):
    list_display = (
        "id",
        "user",
        "total_amount",
        "status",
        "payment_status",
        "created_at",
        "updated_at",
        "paid_at",
    )
    list_select_related = ("user",)
    search_fields = ("=id", "user__email", "user__username", "user__first_name", "user__last_name")
    list_filter = ("status", "payment_status", "created_at")
    ordering = ("-created_at", "-pk")
    inlines = (OrderItemInline,)


@admin.register(OrderItem)
class OrderItemAdmin(InspectionOnly, admin.ModelAdmin):
    list_display = (
        "id",
        "order",
        "product_unit",
        "auction",
        "purchase_price",
        "purchase_type",
        "created_at",
    )
    list_select_related = ("order", "product_unit__product", "auction__product_unit__product")
    search_fields = (
        "=order__id",
        "=product_unit__id",
        "=auction__id",
        "order__user__email",
        "product_unit__product__name",
    )
    list_filter = ("purchase_type", "created_at")
    ordering = ("-created_at", "-pk")
