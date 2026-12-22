"""Staff suggestions and public product questions using the project's session and CSRF policy."""

from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework.permissions import AllowAny, IsAdminUser
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView

from catalogue.queries import detail_products
from users.views import PublicSessionAuthentication

from .providers.base import ProviderError
from .serializers import ListingRequestSerializer, ProductQuestionSerializer
from .services import answer_product_question, generate_listing


class ListingThrottle(UserRateThrottle):
    """Keep the generation budget separate from normal inventory operations."""

    scope = "ai_listing"
    rate = "5/min"


ERRORS = {
    "timeout": (504, "Listing generation timed out. Please try again."),
    "rate_limited": (429, "Generation limit reached. Please wait before trying again."),
    "refused": (422, "Couldn’t generate a listing. Please rephrase the product details."),
    "invalid_response": (502, "The generated listing was invalid. Please try again."),
    "unavailable": (503, "The listing assistant is unavailable. You can still enter details manually."),
}


@method_decorator(never_cache, name="dispatch")
class GenerateListingView(APIView):
    """Return editable suggestions only. Saving still requires the inventory endpoint."""

    permission_classes = [IsAdminUser]
    throttle_classes = [ListingThrottle]

    def post(self, request):
        """Validate before spending credits and expose only approved error messages."""
        serializer = ListingRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            return Response(generate_listing(**serializer.validated_data))
        except ProviderError as error:
            code = str(error)
            status, detail = ERRORS.get(code, ERRORS["unavailable"])
            return Response({"detail": detail}, status=status)


class ProductQuestionThrottle(UserRateThrottle):
    """Use a separate credit budget per signed-in user or anonymous client IP."""

    scope = "ai_product_question"
    rate = "5/min"


@method_decorator(never_cache, name="dispatch")
class ProductQuestionView(APIView):
    """Allow public questions while enforcing CSRF for guests and signed-in users."""

    authentication_classes = [PublicSessionAuthentication]
    permission_classes = [AllowAny]
    throttle_classes = [ProductQuestionThrottle]

    def post(self, request, product_id):
        """Match direct product visibility, including sold or closed listings."""
        serializer = ProductQuestionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        # Project only the descriptive columns. No prices, units or auction annotations.
        products = detail_products().values(
            "name", "category__name", "description", "specifications", "tags",
        )
        product = get_object_or_404(products, pk=product_id)
        try:
            return Response(answer_product_question(product, **serializer.validated_data))
        except ProviderError as error:
            # Keep the shared status mapping but never return provider diagnostics.
            status, _ = ERRORS.get(str(error), ERRORS["unavailable"])
            return Response({
                "detail": "The AI assistant is temporarily unavailable. Please try again later."
            }, status=status)
