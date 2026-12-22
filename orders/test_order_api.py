"""Order and win histories are private, deterministic and bounded by page size."""

from django.test import override_settings
from django.utils import timezone

from .api_testing import CustomerAPITestCase
from .models import Order
from .test_auction_payments import win_auction
from .test_cart_services import buy_now_auction

ORDERS = "/api/orders/"
WINS = "/api/auctions/my-wins/"


class HistoryAPITests(CustomerAPITestCase):
    """Query budgets include database-backed session and account reads."""

    def test_private_detail_keeps_historical_price_and_purchase_type(self):
        self.add(quantity=2)
        auction = buy_now_auction()
        self.add(auction.product_unit.product)
        receipt = self.submit("/api/checkout/")["order"]
        self.guitar.price = 750
        self.guitar.save()
        path = f"{ORDERS}{receipt['id']}/"
        with self.assertNumQueries(4):
            detail = self.client.get(path).json()
        self.assertEqual(detail["total_amount"], "1500.00")
        self.assertEqual(len(detail["items"]), 3)
        for item in detail["items"]:
            self.assertEqual(item["purchase_price"], "500.00")
            self.assertEqual(set(item["product"]), {"id", "name", "image"})
            self.assertNotIn("product_unit", item)
            if item["purchase_type"] == "BUY_NOW":
                self.assertEqual(item["auction_id"], auction.pk)
            else:
                self.assertIsNone(item["auction_id"])
                self.assertEqual(item["product"]["name"], "Guitar")
        summary = self.client.get(ORDERS).json()["results"][0]
        self.assertEqual(summary["item_count"], 3)
        self.assertEqual(summary["purchase_types"], ["BUY_NOW", "FIXED_PRICE"])

    def test_other_orders_are_hidden(self):
        order = Order.objects.create(user=self.other, total_amount=100)
        self.assertEqual(self.client.get(ORDERS).json()["count"], 0)
        foreign = self.client.get(f"{ORDERS}{order.pk}/")
        missing = self.client.get(ORDERS + "999999/")
        self.assertEqual(foreign.status_code, 404)
        self.assertEqual(foreign.json(), missing.json())

    def test_cancelled_attempt_and_retry_in_history(self):
        self.add()
        with override_settings(MOCK_PAYMENT_OUTCOME="FAILURE"):
            failed = self.submit("/api/checkout/", status=402)["order"]
        paid = self.submit("/api/checkout/")["order"]
        data = self.client.get(ORDERS).json()["results"]
        self.assertEqual([row["id"] for row in data], [paid["id"], failed["id"]])
        self.assertEqual(data[1]["payment_status"], "FAILED")
        self.assertEqual(data[1]["status"], "CANCELLED")
        self.assertEqual(data[1]["item_count"], 1)

    def test_order_ties_pagination_and_query_count(self):
        stamp = timezone.now()
        for size in (1, 22):
            while Order.objects.count() < size:
                Order.objects.create(user=self.customer, created_at=stamp, total_amount=100)
            with self.assertNumQueries(4):
                data = self.client.get(ORDERS).json()
            self.assertEqual(data["count"], size)
        self.assertEqual(len(data["results"]), 20)
        self.assertEqual(data["results"][0]["purchase_types"], [])
        last = self.client.get(ORDERS + "?page=2").json()
        self.assertEqual(len(last["results"]), 2)
        self.assertEqual(
            [row["id"] for row in data["results"] + last["results"]],
            list(Order.objects.order_by("-pk").values_list("pk", flat=True)),
        )

    def test_private_wins_awaiting_and_paid(self):
        win_auction(self.other)
        paid = win_auction(self.customer)
        receipt = self.submit(f"/api/auctions/{paid.pk}/pay/")
        with self.assertNumQueries(4):
            page = self.client.get(WINS).json()
        self.assertEqual(page["count"], 1)
        win = page["results"][0]
        self.assertEqual(win["order_id"], receipt["order"]["id"])
        self.assertEqual(win["status"], "SOLD")
        self.assertTrue(win["payment_completed"])
        self.assertFalse(win["payment_required"])
        self.assertEqual(win["winning_price"], "2100.25")
        self.assertEqual(win["product_id"], paid.product_unit.product_id)
        self.assertEqual(win["product_name"], paid.product_unit.product.name)
        self.assertNotIn("reserve_price", win)
        self.assertNotIn("winner", win)
        pending = win_auction(self.customer)
        with self.assertNumQueries(4):
            rows = self.client.get(WINS).json()["results"]
        self.assertEqual([row["id"] for row in rows], [pending.pk, paid.pk])
        self.assertIsNone(rows[0]["order_id"])
        self.assertTrue(rows[0]["payment_required"])
        self.assertFalse(rows[0]["payment_completed"])
        self.assertEqual(self.client.get(WINS + "?page_size=1&page=2").json()["results"], [win])
