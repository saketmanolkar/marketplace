# Compare stored currency amounts exactly after reading them back from PostgreSQL.
from decimal import Decimal

# Test access with ordinary accounts and explicit view permissions.
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
# Separate model validation, database rejection and protected foreign key failures.
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
# Use the test client and named admin URLs to check access and timestamps.
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

# Create a complete listing before inserting history directly through the Bid model.
from catalogue.services import save_product_with_stock

from .models import Bid
from .tests import listing, terms


class BidData(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.auction = terms()
        save_product_with_stock(listing(), 1, auction=cls.auction)
        cls.bidder = get_user_model().objects.create_user(
            email="sam@example.com", first_name="Sam", last_name="Lee"
        )
        cls.other = get_user_model().objects.create_user(
            email="alex@example.com", first_name="Alex", last_name="Shah"
        )


# These tests cover stored records. Bid acceptance and price updates have separate service tests.
class BidTests(BidData):
    def test_creation_records_amount_and_time_without_changing_auction(self):
        price = self.auction.current_price
        bid = Bid.objects.create(auction=self.auction, bidder=self.bidder, amount="125.25")
        bid.refresh_from_db()
        self.assertEqual(bid.amount, Decimal("125.25"))
        self.assertTrue(timezone.is_aware(bid.created_at))
        self.assertEqual(self.auction.bids.get(), bid)
        self.assertEqual(self.bidder.bids.get(), bid)
        self.auction.refresh_from_db()
        self.assertEqual(self.auction.current_price, price)
        self.assertIsNone(self.auction.winner_id)

    def test_repeated_bidders_and_separate_user_histories(self):
        first = Bid.objects.create(auction=self.auction, bidder=self.bidder, amount=110)
        second = Bid.objects.create(auction=self.auction, bidder=self.other, amount=120)
        third = Bid.objects.create(auction=self.auction, bidder=self.bidder, amount=130)
        self.assertEqual(list(self.auction.bids.order_by("-created_at", "-id")), [third, second, first])
        self.assertEqual(list(self.bidder.bids.order_by("-created_at", "-id")), [third, first])
        self.assertEqual(self.other.bids.get(), second)
        self.assertEqual(self.auction.bids.order_by("-amount", "id").first(), third)

    def test_required_fields_foreign_keys_and_precision(self):
        valid = {"auction_id": self.auction.pk, "bidder_id": self.bidder.pk, "amount": "0.01"}
        for key, value in (
            ("auction_id", None), ("bidder_id", None), ("auction_id", -1), ("bidder_id", -1),
            ("amount", None), ("amount", 0), ("amount", -1), ("amount", "0.001"),
            ("amount", "10000000000.00"),
        ):
            with self.subTest(key=key, value=value), self.assertRaises(ValidationError) as error:
                Bid.objects.create(**{**valid, key: value})
            self.assertIn(key.removesuffix("_id"), error.exception.message_dict)
        self.assertFalse(Bid.objects.exists())
        Bid.objects.create(**valid)

    def test_database_rejects_invalid_inserts_that_skip_validation(self):
        valid = {"auction": self.auction, "bidder": self.bidder, "amount": 100}
        for key, value in (("auction", None), ("bidder", None), ("amount", None),
                           ("amount", 0), ("amount", -1)):
            with self.subTest(key=key, value=value), self.assertRaises(IntegrityError), transaction.atomic():
                Bid.objects.bulk_create([Bid(**{**valid, key: value})])

    def test_bid_protects_both_related_records(self):
        bid = Bid.objects.create(auction=self.auction, bidder=self.bidder, amount=110)
        for parent in (self.auction, self.bidder):
            with self.subTest(parent=parent), self.assertRaises(ProtectedError):
                parent.delete()
        self.assertEqual(Bid.objects.get(), bid)

    def test_immutable_through_model_and_bulk_operations(self):
        bid = Bid.objects.create(auction=self.auction, bidder=self.bidder, amount=110)
        bid.amount = 999
        with self.assertRaises(ValidationError):
            bid.save()
        with self.assertRaises(ValidationError):
            bid.delete()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Bid.objects.filter(pk=bid.pk).update(bidder=self.other)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Bid.objects.filter(pk=bid.pk).delete()
        bid.refresh_from_db()
        self.assertEqual(bid.amount, 110)
        self.assertEqual(bid.bidder, self.bidder)


class BidAdminTests(BidData):
    def setUp(self):
        self.bid = Bid.objects.create(auction=self.auction, bidder=self.bidder, amount="125.25")
        self.index = reverse("admin:auctions_bid_changelist")
        self.detail = reverse("admin:auctions_bid_change", args=[self.bid.pk])
        self.staff = get_user_model().objects.create_user(
            email="staff@example.com", first_name="Pat", last_name="Lee", is_staff=True
        )
        self.client.force_login(self.staff)

    def test_view_permission_required_for_history_and_details(self):
        for url in (self.index, self.detail):
            self.assertEqual(self.client.get(url).status_code, 403)
        self.staff.user_permissions.add(Permission.objects.get(codename="view_bid"))
        for url in (self.index, self.detail):
            page = self.client.get(url)
            self.assertContains(page, self.bidder.email)
            self.assertContains(page, f"#{self.auction.pk} – Violin")
            self.assertContains(page, "125.25")
            self.assertContains(page, "Created at")

    def test_search_and_status_filter(self):
        self.staff.user_permissions.add(Permission.objects.get(codename="view_bid"))
        Bid.objects.create(auction=self.auction, bidder=self.other, amount=130)
        for query in (self.bidder.email, "Violin", str(self.auction.pk)):
            response = self.client.get(self.index, {"q": query})
            self.assertContains(response, self.bidder.email)
            if query == self.bidder.email:
                self.assertNotContains(response, self.other.email)
        page = self.client.get(self.index, {"auction__status__exact": "UNSOLD"})
        self.assertNotContains(page, self.bidder.email)

    def test_even_superusers_cannot_add_edit_or_delete_bids(self):
        manager = get_user_model().objects.create_superuser(
            email="manager@example.com", first_name="Kim", last_name="Shah"
        )
        self.client.force_login(manager)
        page = self.client.get(self.index)
        self.assertNotContains(page, "Add bid")
        self.assertNotContains(page, "delete_selected")
        self.assertNotContains(self.client.get(self.detail), 'name="_save"')
        for action in ("add", "change", "delete"):
            args = [] if action == "add" else [self.bid.pk]
            url = reverse(f"admin:auctions_bid_{action}", args=args)
            self.assertEqual(self.client.post(url, {"amount": 999, "post": "yes"}).status_code, 403)
        self.assertEqual(Bid.objects.get().amount, Decimal("125.25"))
