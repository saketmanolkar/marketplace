"""Auction routes mounted under /api/auctions/."""

from django.urls import path

from orders.views import WinnerPaymentView

from . import views

app_name = "auctions"
urlpatterns = [
    path("my-wins/", views.MyWinsView.as_view(), name="my-wins"),
    path("<int:pk>/", views.AuctionView.as_view(), name="detail"),
    path("<int:pk>/bids/", views.BidsView.as_view(), name="bids"),
    path("<int:pk>/pay/", WinnerPaymentView.as_view(), name="pay"),
]
