"""Exercise session security and cart responses through Django's URL configuration."""

from decimal import Decimal
from secrets import token_urlsafe

from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from auctions.test_lifecycle import at
from catalogue.models import ListingType, ProductUnit
from users.test_auth_api import LOGIN, csrf_token, post

from .api_testing import CustomerAPITestCase, session_client
from .models import Cart, CartItem, Order
from .services import add_to_cart
from .test_cart_services import buy_now_auction

CART = "/api/cart/"
ITEMS = CART + "items/"
WRITES = (
    ("post", ITEMS), ("patch", ITEMS + "1/"), ("delete", ITEMS + "1/"),
    ("delete", CART), ("post", "/api/checkout/"), ("post", "/api/auctions/1/pay/"),
    ("post", "/api/auctions/1/bids/"),
)
READS = (CART, "/api/orders/", "/api/orders/1/", "/api/auctions/my-wins/")


class CustomerSecurityTests(CustomerAPITestCase):
    """Check permissions before object lookup and CSRF before form validation."""

    def test_anonymous_and_ineligible_accounts(self):
        staff = self.other
        staff.is_staff = True
        staff.save()
        admin = self.customer
        admin.is_superuser = True
        admin.save()
        for client in (APIClient(enforce_csrf_checks=True), session_client(staff), session_client(admin)):
            for method, url in WRITES + tuple(("get", url) for url in READS):
                with self.subTest(method=method, url=url):
                    response = getattr(client, method)(url)
                    self.assertEqual(response.status_code, 403)
                    self.assertEqual(response.json()["code"], "forbidden")
        self.assertFalse(Cart.objects.exists())

    def test_missing_and_incorrect_csrf_tokens(self):
        for headers in ({}, {"HTTP_X_CSRFTOKEN": "x" * 64}):
            self.client.credentials(**headers)
            for method, path in WRITES:
                with self.subTest(path=path, method=method):
                    response = getattr(self.client, method)(path)
                    self.assertEqual(response.status_code, 403)
                    self.assertEqual(response.json()["code"], "forbidden")

    def test_login_rotates_token_and_new_one_accepts_cart_write(self):
        password = token_urlsafe(24)
        self.customer.set_password(password)
        self.customer.save()
        browser = APIClient(enforce_csrf_checks=True)
        token = csrf_token(browser)
        login = post(browser, LOGIN, {"email": self.customer.email, "password": password}, token)
        self.assertEqual(login.status_code, 200)
        data = {"product_id": self.guitar.pk, "quantity": 1}
        self.assertEqual(post(browser, ITEMS, data, token).status_code, 403)
        self.assertEqual(post(browser, ITEMS, data, csrf_token(browser)).status_code, 201)
        self.assertEqual(Cart.objects.get().user, self.customer)

    def test_unsupported_methods_and_malformed_json(self):
        self.assertEqual(self.client.put(CART).status_code, 405)
        response = self.client.post(ITEMS, "{", content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "invalid_request")


class CartAPITests(CustomerAPITestCase):
    """Cart edits change quantities without reserving or selling stock."""

    def test_empty_cart_is_reusable(self):
        response = self.client.get(CART)
        data = response.json()
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(data["items"], [])
        self.assertEqual((data["total_amount"], data["total_quantity"]), ("0.00", 0))
        self.assertFalse(data["can_checkout"])
        self.assertEqual(self.client.get(CART).json()["id"], data["id"])

    def test_add_increment_replace_remove_and_stock(self):
        before = list(ProductUnit.objects.order_by("pk").values())
        first = self.add()["items"][0]
        self.assertEqual(first["product"], {
            "name": "Guitar", "id": self.guitar.pk, "listing_type": "FIXED_PRICE",
            "image": "/media/products/test.jpg",
        })
        self.assertEqual(first["available_quantity"], 2)
        self.assertTrue(first["can_purchase"])
        self.assertIsNone(first["unavailability_reason"])
        cart = self.add()
        self.assertEqual(cart["total_amount"], "1000.00")
        self.assertEqual(cart["total_quantity"], 2)
        self.assertEqual(len(cart["items"]), 1)
        path = f"{ITEMS}{first['id']}/"
        response = self.client.patch(path, {"quantity": 1}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["items"][0]["subtotal"], "500.00")
        self.assertEqual(self.client.delete(path).status_code, 204)
        self.assertEqual(self.client.delete(path).status_code, 404)
        self.assertFalse(CartItem.objects.exists())
        self.assertEqual(list(ProductUnit.objects.order_by("pk").values()), before)

    def test_strict_inputs_and_missing_product(self):
        for value in (0, -1, True, 1.5, "1", None, 2**63):
            for key in ("product_id", "quantity"):
                body = {"product_id": self.guitar.pk, "quantity": 1, key: value}
                self.assertIn(key, self.submit(ITEMS, body, 400)["errors"])
        for data in ([], {}, {"quantity": 1}, {"product_id": self.guitar.pk},
                     {"product_id": self.guitar.pk, "quantity": 1, "user_id": self.other.pk}):
            self.assertEqual(self.submit(ITEMS, data, 400)["code"], "invalid_request")
        self.submit(ITEMS, {"product_id": 999999, "quantity": 1}, 404)
        self.assertFalse(CartItem.objects.exists())

    def test_patch_cannot_replace_owner_or_product_or_exceed_stock(self):
        line = self.add()["items"][0]
        path = f"{ITEMS}{line['id']}/"
        for data in ({"quantity": 0}, {"quantity": True}, {"quantity": 2, "user": self.other.pk},
                     {"quantity": 1, "product_id": self.listing("Other").pk}):
            self.assertEqual(self.client.patch(path, data, format="json").status_code, 400)
        self.assertEqual(self.client.patch(path, {"quantity": 3}, format="json").status_code, 409)
        data = self.submit(ITEMS, {"product_id": self.guitar.pk, "quantity": 2}, 409)
        self.assertEqual(data["code"], "insufficient_stock")
        self.assertEqual(CartItem.objects.get().quantity, 1)

    def test_other_customers_items_are_hidden_and_clear_is_idempotent(self):
        foreign = add_to_cart(user=self.other, product_id=self.guitar.pk)
        cart = self.add()
        self.add(self.listing("Drums"))
        path = f"{ITEMS}{foreign.pk}/"
        self.assertEqual(self.client.patch(path, {"quantity": 2}, format="json").status_code, 404)
        self.assertEqual(self.client.delete(path).status_code, 404)
        for _ in range(2):
            self.assertEqual(self.client.delete(CART).status_code, 204)
        self.assertEqual(self.client.get(CART).json()["id"], cart["id"])
        self.assertEqual(CartItem.objects.get(), foreign)
        self.assertFalse(ProductUnit.objects.filter(sold=True).exists())
        self.assertFalse(Order.objects.exists())

    def test_prices_and_short_stock_are_live(self):
        self.add(quantity=2)
        self.guitar.price = Decimal("420.75")
        self.guitar.save()
        self.first.sold = True
        self.first.save()
        cart = self.client.get(CART).json()
        self.assertEqual(cart["total_amount"], "841.50")
        self.assertFalse(cart["can_checkout"])
        line = cart["items"][0]
        self.assertEqual(line["unit_price"], "420.75")
        self.assertEqual(line["available_quantity"], 1)
        self.assertFalse(line["can_purchase"])
        self.assertEqual(line["unavailability_reason"], "insufficient_stock")

    def test_pure_auction_and_hybrid_limits(self):
        pure = self.listing("Auction", ListingType.AUCTION)
        error = self.submit(ITEMS, {"product_id": pure.pk, "quantity": 1}, 409)
        self.assertEqual(error["code"], "auction_only")
        product = buy_now_auction().product_unit.product
        self.assertTrue(self.add(product)["can_checkout"])
        for quantity in (1, 2):
            error = self.submit(ITEMS, {"product_id": product.pk, "quantity": quantity}, 400)
            self.assertEqual(error["code"], "buy_now_quantity")
        self.assertEqual(product.available_units, 1)

    def test_expired_hybrid_is_removable(self):
        auction = buy_now_auction()
        product = auction.product_unit.product
        line = self.add(product)["items"][0]
        path = f"{ITEMS}{line['id']}/"
        with at(auction.end_time):
            stale = self.client.get(CART).json()["items"][0]
            self.assertEqual(stale["unavailability_reason"], "buy_now_unavailable")
            self.assertEqual(self.client.patch(path, {"quantity": 1}, format="json").status_code, 409)
            self.assertEqual(self.client.delete(path).status_code, 204)
            self.submit(ITEMS, {"product_id": product.pk, "quantity": 1}, 409)

    def test_cart_reads_are_batched(self):
        self.add()
        for size in (1, 7):
            if size > 1:
                for number in range(6):
                    add_to_cart(user=self.customer, product_id=self.listing(str(number)).pk)
            with CaptureQueriesContext(connection) as queries:
                cart = self.client.get(CART).json()
            self.assertEqual(len(cart["items"]), size)
            # Ignore SAVEPOINT statements from nested atomic blocks in TestCase.
            self.assertEqual(sum(q["sql"].startswith("SELECT") for q in queries), 7)
