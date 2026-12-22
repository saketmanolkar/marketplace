"""Public read-only browsing. Product and inventory writes stay in Django Admin."""

from django.utils import timezone
from rest_framework.generics import GenericAPIView, ListAPIView, RetrieveAPIView
from rest_framework.permissions import AllowAny

from .models import Category
from .pagination import ProductPagination
from .queries import detail_products, load_auctions, marketplace_products
from .serializers import (
    CategorySerializer, ProductDetailSerializer, ProductListSerializer, ProductQuerySerializer,
)


class CategoryListView(ListAPIView):
    """Return the complete category menu in stable database ID order."""

    permission_classes = [AllowAny]
    serializer_class = CategorySerializer
    pagination_class = None
    queryset = Category.objects.order_by("pk")


class ProductListView(GenericAPIView):
    """Serve the filtered grid to guests and signed-in visitors alike."""

    permission_classes = [AllowAny]
    serializer_class = ProductListSerializer
    pagination_class = ProductPagination

    def get(self, request):
        """Use one server timestamp for visibility, ordering and eligibility."""
        # A plain dict preserves explicit blank filter values for validation.
        params = ProductQuerySerializer(data=request.query_params.dict())
        params.is_valid(raise_exception=True)
        now = timezone.now()
        products = marketplace_products(now=now, **params.validated_data)
        page = self.paginate_queryset(products)
        load_auctions(page, now)
        return self.get_paginated_response(self.get_serializer(page, many=True).data)


class ProductDetailView(RetrieveAPIView):
    """Allow direct links to sold and closed listings independently of grid visibility."""

    permission_classes = [AllowAny]
    serializer_class = ProductDetailSerializer
    queryset = detail_products()

    def get_object(self):
        """Use standard DRF lookup and 404 handling before reading the selected round."""
        product = super().get_object()
        load_auctions([product], timezone.now())
        return product
