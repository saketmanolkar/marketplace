from django.contrib import admin

from .models import Auction


@admin.register(Auction)
class AuctionAdmin(admin.ModelAdmin):
    # Configuration is managed on Product. Keep auction history read-only here.
    list_display = ("id", "product_unit", "status", "current_price", "start_time", "end_time", "winner")
    list_select_related = ("product_unit__product", "winner")
    list_filter = ("status",)
    search_fields = ("product_unit__product__name",)
    ordering = ("-start_time", "-pk")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
