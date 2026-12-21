"""Catalogue routes mounted under /api/ alongside the existing account routes."""

from django.urls import path

from . import views

app_name = "catalogue"

urlpatterns = [
    path("categories/", views.CategoryListView.as_view(), name="category-list"),
    path("products/", views.ProductListView.as_view(), name="product-list"),
    path("products/<int:pk>/", views.ProductDetailView.as_view(), name="product-detail"),
]
