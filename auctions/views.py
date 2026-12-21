"""Public auction reads, authenticated bidding and private win history."""

from django.db.models import OuterRef, Subquery
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework.permissions import SAFE_METHODS, AllowAny
from rest_framework.response import Response

from catalogue.queries import auction_state
from config.api import CustomerAPIView
from orders.models import OrderItem, PurchaseType

from .models import Auction, AuctionStatus
from .serializers import (
    AcceptedBidSerializer, AuctionStateSerializer, BidHistorySerializer,
    PlaceBidSerializer, WonAuctionSerializer,
)
from .services import place_bid_with_state


class AuctionView(CustomerAPIView):
    """Provide a public, uncached snapshot without advancing the auction worker."""

    permission_classes = [AllowAny]

    def get(self, request, pk):
        """Look up the requested round even after the product leaves the grid."""
        try:
            auction = auction_state(pk, viewer_id=request.user.pk)
        except Auction.DoesNotExist as error:
            raise Http404 from error
        return Response(AuctionStateSerializer(auction).data)


class BidsView(CustomerAPIView):
    """Guests can read the masked history. Only customers can append a bid."""

    serializer_class = PlaceBidSerializer

    def get_permissions(self):
        """Leave unsafe methods behind both session and customer checks."""
        if self.request.method in SAFE_METHODS:
            return [AllowAny()]
        return super().get_permissions()

    def get(self, request, pk):
        """Distinguish a missing auction from one with an empty history."""
        auction = get_object_or_404(Auction.objects.only("pk"), pk=pk)
        bids = auction.bids.order_by("-created_at", "-pk")
        page = self.paginate_queryset(bids)
        return self.get_paginated_response(BidHistorySerializer(page, many=True).data)

    def post(self, request, pk):
        """Let the locked service decide whether the bid still qualifies."""
        data = self.validated_input()
        bid, auction = place_bid_with_state(auction_id=pk, bidder=request.user, **data)
        return Response({
            "bid": AcceptedBidSerializer(bid).data,
            "auction": AuctionStateSerializer(auction).data,
        }, status=201)


class MyWinsView(CustomerAPIView):
    """Return only competitive wins, never ordinary Buy Now sales."""

    serializer_class = WonAuctionSerializer

    def get(self, request):
        """Find the most recent payment attempt without multiplying auction rows."""
        attempts = OrderItem.objects.filter(
            auction_id=OuterRef("pk"), order__user=request.user,
            purchase_type=PurchaseType.AUCTION_WIN,
        ).order_by("-order__created_at", "-order_id")
        wins = (
            Auction.objects.filter(
                winner=request.user, status__in=(AuctionStatus.AWAITING_PAYMENT, AuctionStatus.SOLD),
            )
            .select_related("product_unit__product")
            .only(
                "id", "status", "current_price", "end_time",
                "product_unit__product__name", "product_unit__product__image",
            )
            .annotate(order_id=Subquery(attempts.values("order_id")[:1]))
            .order_by("-end_time", "-pk")
        )
        page = self.paginate_queryset(wins)
        return self.get_paginated_response(self.get_serializer(page, many=True).data)
