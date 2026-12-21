"""AI assistance routes under /api/ai/."""

from django.urls import path

from .views import GenerateListingView, ProductQuestionView

app_name = "ai"
urlpatterns = [
    path("products/<int:product_id>/ask/", ProductQuestionView.as_view(), name="product-ask"),
    path("generate-listing/", GenerateListingView.as_view(), name="generate-listing"),
]
