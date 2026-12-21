"""Session-owned shopping routes under /api/."""

from django.urls import path

from . import views

app_name = "orders"
urlpatterns = [
    path("cart/", views.CartView.as_view(), name="cart"),
    path("cart/items/", views.AddCartItemView.as_view(), name="add-item"),
    path("cart/items/<int:pk>/", views.CartItemView.as_view(), name="item"),
    path("checkout/", views.CheckoutView.as_view(), name="checkout"),
    path("orders/", views.OrderListView.as_view(), name="order-list"),
    path("orders/<int:pk>/", views.OrderDetailView.as_view(), name="order-detail"),
]
