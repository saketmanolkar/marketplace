# Register the auction and bid history screens with Django Admin.
from django.contrib import admin

# An auction shows the current state. Bids preserve each individual offer.
from .models import Auction, Bid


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


@admin.register(Bid)
class BidAdmin(admin.ModelAdmin):
    list_display = ("id", "auction_label", "bidder", "amount", "created_at")
    # Load the bidder and instrument with each bid to avoid extra queries per row.
    list_select_related = ("auction__product_unit__product", "bidder")
    list_filter = ("created_at", "auction__status")
    search_fields = ("=auction__id", "bidder__email", "auction__product_unit__product__name")
    ordering = ("-created_at", "-pk")
    readonly_fields = list_display
    fields = readonly_fields
    actions = None

    @admin.display(description="Auction", ordering="auction_id")
    def auction_label(self, obj):
        return f"#{obj.auction_id} – {obj.auction}"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
