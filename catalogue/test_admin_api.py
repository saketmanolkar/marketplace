from base64 import b64decode
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework.test import APIClient

from auctions.models import Auction
from auctions.tests import terms
from .models import Category, Product


class InventoryAPITests(TestCase):
    url = "/api/admin/products/"

    def setUp(self):
        media = self.enterContext(TemporaryDirectory())
        self.enterContext(self.settings(MEDIA_ROOT=media))
        self.client = APIClient(enforce_csrf_checks=True)
        self.user = get_user_model().objects.create_superuser(
            "test@example.com", first_name="Admin", last_name="User",
        )
        self.client.force_login(self.user)
        self.token = self.client.get("/api/auth/csrf/").json()["csrf_token"]

    def create(self, **fields):
        data = {
            "name": "Guitar", "category": Category.objects.first().pk,
            "description": "Acoustic", "listing_type": "FIXED_PRICE", "price": "800",
            "specifications": '{"strings":6}', "initial_quantity": "2",
            "image": SimpleUploadedFile("test.gif", b64decode(
                "R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw=="), "image/gif"),
        }
        return self.client.post(self.url, {**data, **fields}, format="multipart", HTTP_X_CSRFTOKEN=self.token)

    def test_permissions(self):
        self.assertEqual(self.client.post(self.url, {}, format="json").status_code, 403)
        for staff in (True, False):
            self.user.is_superuser = False
            self.user.is_staff = staff
            self.user.save()
            self.assertEqual(self.client.get(self.url).status_code, 403)
            self.assertEqual(self.create().status_code, 403)

    def test_upload_edit_and_restock(self):
        response = self.create()
        self.assertEqual(response.status_code, 201, response.data)
        product = Product.objects.get()
        url = f"{self.url}{product.pk}/"
        self.assertEqual(product.units.count(), 2)
        self.assertEqual(self.client.patch(url, {"name": "Edited"}, format="multipart",
                                           HTTP_X_CSRFTOKEN=self.token).status_code, 200)
        self.assertEqual(self.client.post(url+"stock/", {"quantity": 3}, format="json",
                                          HTTP_X_CSRFTOKEN=self.token).status_code, 200)
        row = self.client.get(self.url).json()["products"][0]
        self.assertEqual((row["name"], row["available"], row["specifications"]), ("Edited", 5, {"strings": 6}))
        self.assertTrue(row["image"])

    def test_auction_terms(self):
        auction = terms()
        response = self.create(listing_type="AUCTION_BUY_NOW", initial_quantity="1",
                               starting_price="100", reserve_price="200", minimum_increment="10",
                               start_time=auction.start_time.isoformat(), end_time=auction.end_time.isoformat())
        self.assertEqual(response.status_code, 201, response.data)
        url = f"{self.url}{response.data['id']}/"
        response = self.client.patch(url, {"reserve_price": "220"}, format="json", HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(Auction.objects.get().reserve_price, 220)
        self.assertEqual(self.client.post(url+"stock/", {"quantity": 1}, format="json",
                                          HTTP_X_CSRFTOKEN=self.token).status_code, 400)
