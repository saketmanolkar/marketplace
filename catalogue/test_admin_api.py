from base64 import b64decode
from datetime import timedelta
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from auctions.models import Auction
from auctions.services import advance_auction, place_bid
from auctions.test_bid_placement import active_auction, customer
from auctions.tests import terms
from orders.models import Cart, CartItem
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

    def schedule(self, auction, start, end):
        return self.client.post(
            f"{self.url}{auction.product_unit.product_id}/reschedule/",
            {"auction_id": auction.pk, "start_time": start, "end_time": end},
            format="multipart", HTTP_X_CSRFTOKEN=self.token,
        )

    def test_ist_schedule_and_worker_boundaries(self):
        india = ZoneInfo("Asia/Kolkata")
        start = (timezone.now().astimezone(india) + timedelta(days=2)).replace(
            hour=0, minute=15, second=0, microsecond=0)
        end = start + timedelta(hours=1)
        for kind in ("AUCTION", "AUCTION_BUY_NOW"):
            response = self.create(listing_type=kind, initial_quantity="1",
                                   starting_price="100", reserve_price="200", minimum_increment="10",
                                   start_time=start.strftime("%Y-%m-%dT%H:%M"),
                                   end_time=end.strftime("%Y-%m-%dT%H:%M"))
            self.assertEqual(response.status_code, 201, response.data)
            auction = Auction.objects.get(product_unit__product_id=response.data["id"])
            self.assertEqual(auction.start_time, start)
            self.assertEqual(auction.end_time, end)
            row = self.client.get(self.url).json()["products"][0]
            self.assertEqual(row["terms"]["start_time"], start.isoformat())
            self.assertTrue(row["can_reschedule"])
            self.assertEqual(self.schedule(auction, end, start).status_code, 400)
            later = end + timedelta(hours=1)
            response = self.schedule(auction, end.strftime("%Y-%m-%dT%H:%M"), later.isoformat())
            self.assertEqual(response.status_code, 200, response.data)
            with patch("django.utils.timezone.now", return_value=start):
                self.assertIsNone(advance_auction(auction.pk))
            with patch("django.utils.timezone.now", return_value=end):
                self.assertEqual(advance_auction(auction.pk), "ACTIVE")
            with patch("django.utils.timezone.now", return_value=later):
                self.assertEqual(advance_auction(auction.pk), "UNSOLD")

    def test_reschedule_live_then_relist_unsold_preserving_history(self):
        auction = active_auction()
        future = terms()
        response = self.schedule(auction, future.start_time.isoformat(), future.end_time.isoformat())
        self.assertEqual(response.status_code, 200, response.data)
        auction.refresh_from_db()
        self.assertEqual(auction.status, "SCHEDULED")
        with patch("django.utils.timezone.now", return_value=auction.end_time):
            self.assertEqual(advance_auction(auction.pk), "UNSOLD")
        row = self.client.get(self.url).json()["products"][0]
        self.assertEqual(row["auction_status"], "UNSOLD")
        self.assertTrue(row["can_reschedule"])
        response = self.schedule(auction, future.start_time.isoformat(), future.end_time.isoformat())
        self.assertEqual(response.status_code, 200, response.data)
        self.assertNotEqual(response.data["auction_id"], auction.pk)
        self.assertEqual(self.client.get(self.url).json()["products"][0]["auction_status"], "SCHEDULED")
        self.assertEqual(self.schedule(auction, future.start_time.isoformat(), future.end_time.isoformat()).status_code, 400)
        self.assertEqual(Auction.objects.count(), 2)

    def test_bids_block_reschedule_and_delete(self):
        auction = active_auction()
        place_bid(auction_id=auction.pk, bidder=customer(1), amount=2000)
        future = terms()
        self.assertFalse(self.client.get(self.url).json()["products"][0]["can_reschedule"])
        self.assertEqual(self.schedule(auction, future.start_time.isoformat(), future.end_time.isoformat()).status_code, 400)
        url = f"{self.url}{auction.product_unit.product_id}/"
        self.assertEqual(self.client.delete(url, HTTP_X_CSRFTOKEN=self.token).status_code, 400)
        self.assertTrue(auction.bids.exists())

    def test_delete_with_cart_and_sold_protection(self):
        self.create()
        product = Product.objects.get()
        cart = Cart.objects.create(user=customer(1))
        CartItem.objects.create(cart=cart, product=product, quantity=1)
        url = f"{self.url}{product.pk}/"
        self.assertEqual(self.client.delete(url).status_code, 403)
        product.units.update(sold=True)
        self.assertEqual(self.client.delete(url, HTTP_X_CSRFTOKEN=self.token).status_code, 400)
        product.units.update(sold=False)
        self.assertEqual(self.client.delete(url, HTTP_X_CSRFTOKEN=self.token).status_code, 204)
        self.assertFalse(Product.objects.exists())
        self.assertFalse(cart.items.exists())
