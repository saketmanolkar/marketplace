"""Session endpoints for same-origin browser clients, including a proxied React app."""

from django.contrib.auth import login, logout
from django.middleware.csrf import get_token
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import status
from rest_framework.authentication import SessionAuthentication
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import AccountSerializer, LoginSerializer, RegistrationSerializer


class PublicSessionAuthentication(SessionAuthentication):
    """Require CSRF even before a browser has an authenticated session."""

    def authenticate(self, request):
        """DRF checks signed-in users. Check anonymous registration and login here too."""
        session = super().authenticate(request)
        if session is None:
            self.enforce_csrf(request)
        return session


@method_decorator(never_cache, name="dispatch")
class AccountView(APIView):
    """Keep identity and CSRF responses out of browser and shared caches."""

    # A session is required unless an endpoint explicitly allows anonymous visitors.
    permission_classes = [IsAuthenticated]


class CsrfView(AccountView):
    """Let React obtain a masked token before its first POST and again after login."""

    permission_classes = [AllowAny]

    def get(self, request):
        # get_token tells Django's CSRF middleware to set the matching cookie.
        # React sends this JSON value in X-CSRFToken alongside the browser's cookies.
        # Let public pages skip an expected anonymous 403 from /me/. Only that
        # protected endpoint supplies account details. This response is never cached.
        response = Response({"csrf_token": get_token(request)})
        response["X-Authenticated"] = "1" if request.user.is_authenticated else "0"
        return response


class RegisterView(AccountView):
    """Create a customer without starting a session or changing the current login."""

    permission_classes = [AllowAny]
    authentication_classes = [PublicSessionAuthentication]

    def post(self, request):
        serializer = RegistrationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return Response(AccountSerializer(user).data, status=status.HTTP_201_CREATED)


class LoginView(AccountView):
    """Allow customers and administrators to establish a Django session."""

    permission_classes = [AllowAny]
    authentication_classes = [PublicSessionAuthentication]

    def post(self, request):
        serializer = LoginSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data["user"]
        # Django replaces the anonymous session key and rotates the CSRF secret.
        # The browser receives an HttpOnly session cookie. Fetch /csrf/ again for the next POST.
        login(request, user)
        return Response(AccountSerializer(user).data)


class LogoutView(AccountView):
    """Invalidate the server-side session through a CSRF-checked POST only."""

    def post(self, request):
        logout(request)
        return Response({"message": "Logged out successfully."})


class CurrentUserView(AccountView):
    """Read only the identity supplied by the authenticated session."""

    def get(self, request):
        return Response(AccountSerializer(request.user).data)
