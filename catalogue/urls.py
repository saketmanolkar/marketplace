"""Catalogue routes mounted under /api/ alongside the existing account routes."""

from django.urls import path

from . import admin_api, views

app_name = "catalogue"

urlpatterns = [
    path("admin/products/", admin_api.ProductsView.as_view(), name="admin-products"),
    path("admin/products/<int:pk>/", admin_api.ProductEditView.as_view(), name="admin-product"),
    path("admin/products/<int:pk>/stock/", admin_api.StockView.as_view(), name="admin-stock"),
    path("admin/products/<int:pk>/reschedule/", admin_api.RescheduleView.as_view(), name="admin-reschedule"),
    path("categories/", views.CategoryListView.as_view(), name="category-list"),
    path("products/", views.ProductListView.as_view(), name="product-list"),
    path("products/<int:pk>/", views.ProductDetailView.as_view(), name="product-detail"),
]
