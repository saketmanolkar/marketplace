"""Shared test clients for session-protected customer endpoints."""

from rest_framework.test import APIClient

from users.test_auth_api import csrf_token

from .tests import StoreData


def session_client(user):
    """Use a database-backed session and send the masked CSRF token on requests."""
    client = APIClient(enforce_csrf_checks=True)
    client.force_login(user)
    client.credentials(HTTP_X_CSRFTOKEN=csrf_token(client))
    return client


class CustomerAPITestCase(StoreData):
    """Reuse the two-customer store fixtures and real session authentication."""

    def setUp(self):
        """Give each test an independent signed-in browser."""
        self.client = session_client(self.customer)

    def add(self, product=None, quantity=1):
        """Add via the public HTTP contract and return the resulting cart."""
        response = self.client.post("/api/cart/items/", {
            "product_id": (product or self.guitar).pk, "quantity": quantity,
        }, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def submit(self, path, data=None, status=201):
        """Submit a payment or command and check the HTTP outcome before reading JSON."""
        response = self.client.post(path, data if data is not None else {}, format="json")
        self.assertEqual(response.status_code, status, response.content)
        return response.json()
