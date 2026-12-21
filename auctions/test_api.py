"""Public polling, masked history and CSRF-protected bid submission."""

from datetime import timedelta
from unittest.mock import patch

from django.db import IntegrityError
from django.test import TestCase
from django.utils.dateparse import parse_datetime

from orders.api_testing import session_client
from orders.test_cart_services import buy_now_auction

from .models import Auction, Bid
from .services import advance_auction, place_bid
from .test_bid_placement import active_auction, customer
from .test_lifecycle import at, scheduled_auction


class AuctionAPITests(TestCase):
    """Auction terms are public. User profiles and winner identities stay private."""

    @classmethod
    def setUpTestData(cls):
        """Create an active round whose opening price and reserve are different."""
        cls.auction = active_auction()
        cls.path = f"/api/auctions/{cls.auction.pk}/"
        cls.history = cls.path + "bids/"
        cls.first = customer(1)
        cls.second = customer(2)

    def bid(self, amount, bidder=None, auction=None):
        """Populate accepted history through the real service."""
        return place_bid(auction_id=(auction or self.auction).pk, bidder=bidder or self.first, amount=amount)

    def test_public_snapshot_is_read_only_and_uncached(self):
        before = list(Auction.objects.values())
        with self.assertNumQueries(1):
            response = self.client.get(self.path)
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response["Cache-Control"])
        data = response.json()
        self.assertEqual(set(data), {
            "id", "product_id", "listing_type", "status", "start_time", "end_time",
            "starting_price", "minimum_increment", "current_price", "current_bid",
            "bid_count", "minimum_next_bid", "buy_now_price", "can_buy_now", "can_bid",
            "is_expired", "server_time", "reserve_price", "reserve_met", "viewer_result",
        })
        self.assertEqual(data["product_id"], self.auction.product_unit.product_id)
        self.assertEqual(data["listing_type"], "AUCTION")
        self.assertEqual(data["starting_price"], data["current_price"])
        self.assertEqual(data["minimum_next_bid"], "1000.00")
        self.assertEqual(data["minimum_increment"], "100.00")
        self.assertIsNone(data["current_bid"])
        self.assertIsNone(data["viewer_result"])
        self.assertEqual(data["reserve_price"], "2000.00")
        self.assertIs(data["reserve_met"], False)
        self.assertIsNone(data["buy_now_price"])
        self.assertTrue(data["can_bid"])
        self.assertFalse(data["can_buy_now"])
        self.assertEqual(data["bid_count"], 0)
        self.assertEqual(self.client.get(self.history).json(), {
            "count": 0, "next": None, "previous": None, "results": [],
        })
        self.assertEqual(before, list(Auction.objects.values()))
        self.assertFalse(Bid.objects.exists())

    def test_opening_bid_is_accepted_history(self):
        self.bid(1000)
        with self.assertNumQueries(1):
            state = self.client.get(self.path).json()
        self.assertEqual(state["current_bid"], "1000.00")
        self.assertEqual(state["minimum_next_bid"], "1100.00")
        self.assertEqual(state["bid_count"], 1)
        self.assertIs(state["reserve_met"], False)
        self.bid(2000, bidder=self.second)
        self.assertIs(self.client.get(self.path).json()["reserve_met"], True)

    def test_hybrid_price_ceiling(self):
        auction = buy_now_auction()
        path = f"/api/auctions/{auction.pk}/"
        data = self.client.get(path).json()
        self.assertTrue(data["can_buy_now"])
        self.assertEqual(data["buy_now_price"], "500.00")
        self.assertEqual(data["reserve_price"], "150.00")
        self.bid(500, auction=auction)
        data = self.client.get(path).json()
        self.assertFalse(data["can_buy_now"])
        self.assertTrue(data["can_bid"])

    def test_scheduled_and_expired_rounds_do_not_transition_on_get(self):
        scheduled = scheduled_auction()
        data = self.client.get(f"/api/auctions/{scheduled.pk}/").json()
        self.assertEqual(data["status"], "SCHEDULED")
        self.assertFalse(data["can_bid"])
        self.assertFalse(data["is_expired"])
        auction = buy_now_auction()
        with at(auction.end_time):
            data = self.client.get(f"/api/auctions/{auction.pk}/").json()
        self.assertEqual(parse_datetime(data["server_time"]), auction.end_time)
        self.assertEqual(data["status"], "ACTIVE")
        self.assertTrue(data["is_expired"])
        self.assertFalse(data["can_bid"])
        self.assertFalse(data["can_buy_now"])
        auction.refresh_from_db()
        self.assertEqual(auction.status, "ACTIVE")

    def test_winner_is_private_even_on_closed_round(self):
        self.bid("2100.25")
        with at(self.auction.end_time):
            advance_auction(self.auction.pk)
        response = self.client.get(self.path)
        self.assertEqual(response.json()["status"], "AWAITING_PAYMENT")
        self.assertFalse(response.json()["can_bid"])
        self.assertIs(response.json()["reserve_met"], True)
        self.assertEqual(response.json()["reserve_price"], "2000.00")
        for text in ("winner", "bidder", self.first.email):
            self.assertNotIn(text, response.content.decode())

    def test_only_participants_get_personal_results_before_and_after_payment(self):
        self.bid(1900)
        self.bid(2100, bidder=self.second)
        loser, winner, observer = (session_client(user) for user in (self.first, self.second, customer(3)))
        self.assertIsNone(loser.get(self.path).json()["viewer_result"])
        with at(self.auction.end_time):
            advance_auction(self.auction.pk)
        self.assertEqual(loser.post(self.path + "pay/", {}, format="json").status_code, 403)
        for status in ("AWAITING_PAYMENT", "SOLD"):
            if status == "SOLD":
                self.assertEqual(winner.post(self.path + "pay/", {}, format="json").status_code, 201)
            for client, result in ((winner, "WON"), (loser, "LOST"), (observer, None), (self.client, None)):
                response = client.get(self.path)
                self.assertIn("no-store", response["Cache-Control"])
                data = response.json()
                self.assertEqual(data["status"], status)
                self.assertEqual(data["viewer_result"], result)
                self.assertNotIn("winner_id", data)
                self.assertNotIn("viewer_bids", data)

    def test_below_reserve_has_no_personal_winner_or_loser(self):
        self.bid(1200)
        with at(self.auction.end_time):
            advance_auction(self.auction.pk)
        state = session_client(self.first).get(self.path).json()
        self.assertEqual(state["status"], "UNSOLD")
        self.assertIsNone(state["viewer_result"])

    def test_unknown_round_and_unsupported_methods(self):
        missing = "/api/auctions/999999/"
        for path in (missing, missing + "bids/"):
            self.assertEqual(self.client.get(path).status_code, 404)
        browser = session_client(self.first)
        self.assertEqual(browser.post(missing + "bids/", {"amount": 2000}, format="json").status_code, 404)
        self.assertEqual(browser.delete(self.history).status_code, 405)
        self.assertEqual(browser.post(self.path).status_code, 405)

    def test_scoped_masking_reverse_order_and_timestamp_ties(self):
        # Use the same time for all bids to exercise the secondary key.
        with at(self.auction.start_time):
            bids = [self.bid(1000), self.bid(1100, self.second), self.bid(1200)]
        response = self.client.get(self.history)
        rows = response.json()["results"]
        self.assertEqual([row["id"] for row in rows], [bid.pk for bid in reversed(bids)])
        self.assertEqual(set(rows[0]), {"id", "created_at", "amount", "bidder"})
        self.assertEqual(rows[0]["amount"], "1200.00")
        self.assertRegex(rows[0]["bidder"], r"^Bidder [A-F0-9]{16}$")
        self.assertEqual(rows[0]["bidder"], rows[2]["bidder"])
        self.assertNotEqual(rows[0]["bidder"], rows[1]["bidder"])
        self.assertEqual(rows, self.client.get(self.history).json()["results"])
        for text in ("bidder_id", "reserve", self.first.email, self.first.first_name, self.second.email):
            self.assertNotIn(text, response.content.decode())
        other = active_auction()
        self.bid(1000, auction=other)
        another = self.client.get(f"/api/auctions/{other.pk}/bids/").json()["results"][0]
        self.assertNotEqual(another["bidder"], rows[0]["bidder"])

    def test_history_pagination_and_query_budget(self):
        self.bid(1000)
        with self.assertNumQueries(3):
            self.assertEqual(self.client.get(self.history).json()["count"], 1)
        for number in range(1, 51):
            self.bid(1000 + number * 100)
        with self.assertNumQueries(3):
            page = self.client.get(self.history).json()
        self.assertEqual(len(page["results"]), 20)
        self.assertEqual(page["count"], 51)
        self.assertIn("page=2", page["next"])
        with self.assertNumQueries(3):
            large = self.client.get(self.history + "?page_size=100").json()
        self.assertEqual(len(large["results"]), 50)
        last = self.client.get(self.history + "?page_size=50&page=2").json()
        self.assertEqual(len(last["results"]), 1)
        self.assertIsNone(last["next"])
        self.assertEqual(self.client.get(self.history + "?page=9").status_code, 404)
        with self.assertNumQueries(1):
            self.assertEqual(self.client.get(self.path).json()["bid_count"], 51)


class PlaceBidAPITests(TestCase):
    """Bids must reach the transactional service without accepting client state."""

    def setUp(self):
        """Give the bidder a real signed-in session and current CSRF token."""
        self.auction = active_auction()
        self.client = session_client(customer(3))
        self.path = f"/api/auctions/{self.auction.pk}/"

    def submit(self, amount, expected_status, **extra):
        """Send a bid, checking status before returning its receipt or public error."""
        response = self.client.post(self.path + "bids/", {"amount": amount, **extra}, format="json")
        self.assertEqual(response.status_code, expected_status, response.content)
        return response.json()

    def test_success_and_extension_are_visible_immediately(self):
        with at(self.auction.end_time - timedelta(seconds=30)):
            response = self.submit("1234.56", 201)
            polled = self.client.get(self.path).json()
        self.assertEqual(response["auction"], polled)
        self.assertEqual(set(response["bid"]), {"id", "amount", "created_at"})
        self.assertEqual(response["bid"]["id"], Bid.objects.get().pk)
        self.assertEqual(polled["current_price"], "1234.56")
        self.assertEqual(polled["current_bid"], "1234.56")
        self.assertEqual(polled["minimum_next_bid"], "1334.56")
        self.assertEqual(parse_datetime(polled["end_time"]), self.auction.end_time + timedelta(minutes=2))

    def test_invalid_amounts_and_forged_fields(self):
        for amount in (None, True, 1000.25, "NaN", "Infinity", 0, -1000, "1234.001",
                       "1_000", "10000000000.00", {}, "1e999"):
            with self.subTest(amount=amount):
                self.assertEqual(self.submit(amount, 400)["code"], "invalid_request")
        for key in ("bidder", "bidder_id", "user_id", "winner", "current_price", "status"):
            self.submit(1100, 400, **{key: 1})
        self.assertFalse(Bid.objects.exists())

    def test_rejected_bids_return_the_locked_minimum(self):
        below = self.submit("999.99", 409)
        self.assertEqual(below["code"], "below_starting_price")
        self.assertEqual(below["minimum_next_bid"], "1000.00")
        self.submit(1000, 201)
        below = self.submit("1099.99", 409)
        self.assertEqual(below["code"], "below_minimum_bid")
        self.assertEqual(below["minimum_next_bid"], "1100.00")
        self.assertEqual(Bid.objects.count(), 1)

    def test_early_expired_and_closed_rounds(self):
        with at(self.auction.start_time - timedelta(seconds=1)):
            self.assertEqual(self.submit(1000, 409)["code"], "auction_not_started")
        with at(self.auction.end_time):
            self.assertEqual(self.submit(1000, 409)["code"], "auction_expired")
            advance_auction(self.auction.pk)
        self.assertEqual(self.submit(1000, 409)["code"], "auction_not_active")
        self.assertFalse(Bid.objects.exists())

    def test_failure_after_bid_insert_rolls_back_and_logs_privately(self):
        with patch.object(Auction, "save", side_effect=IntegrityError("private diagnostic")):
            with self.assertLogs("config.api", level="ERROR") as logs:
                error = self.submit(1200, 500)
        self.assertIn("private diagnostic", str(logs.output))
        self.assertNotIn("private diagnostic", str(error))
        self.assertFalse(Bid.objects.exists())
        self.auction.refresh_from_db()
        self.assertEqual(self.auction.current_price, self.auction.starting_price)
