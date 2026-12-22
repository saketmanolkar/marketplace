"""Catalogue integration tests against Django's isolated PostgreSQL test database."""

from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

from django.test import TestCase
from django.utils import timezone
from PIL import Image
from rest_framework.test import APIClient

from auctions.models import Auction, AuctionStatus, Bid
from auctions.services import advance_auction, place_bid
from auctions.test_bid_placement import customer
from auctions.test_lifecycle import at
from auctions.tests import listing, terms
from orders.services import add_to_cart, checkout_cart, pay_for_won_auction

from .models import Category, CategoryName, ListingType, Product, ProductUnit
from .services import save_product_with_stock

CATEGORIES = "/api/categories/"
PRODUCTS = "/api/products/"


def detail_url(product):
    """Exercise the public URL contract independently of named URL reversal."""
    return f"{PRODUCTS}{product.pk}/"


def fixed(name="Yamaha F310", price="500.25", quantity=1, **changes):
    """Create physical inventory through the same service as the admin form."""
    product = listing(ListingType.FIXED_PRICE)
    product.name = name
    product.description = "Acoustic guitar"
    product.specifications = {"strings": 6, "body": {"wood": "spruce"}, "sizes": [1, 2]}
    product.image = "products/guitar photo.jpg"
    product.price = price
    for field, value in changes.items():
        setattr(product, field, value)
    save_product_with_stock(product, quantity)
    return product


def live(kind=ListingType.AUCTION, *, end=None, opening=100):
    """Schedule on an earlier clock, then activate through the real worker service."""
    now = timezone.now()
    with at(now - timedelta(hours=2)):
        auction = terms(
            starting_price=opening, reserve_price=987, minimum_increment=5,
            end_time=end or now + timedelta(hours=1),
        )
        save_product_with_stock(listing(kind), 1, auction=auction)
    advance_auction(auction.pk)
    auction.refresh_from_db()
    return auction


class CatalogueTests(TestCase):
    """Shared request helpers keep response and query assertions on rendered JSON."""

    client_class = APIClient

    def grid(self, **params):
        """Return a successful page including its navigation links."""
        response = self.client.get(PRODUCTS, params)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def ids(self, **params):
        """Preserve result order and duplicates when checking the grid."""
        return [item["id"] for item in self.grid(**params)["results"]]

    def detail(self, product):
        """Read a listing without assuming it belongs on the grid."""
        response = self.client.get(detail_url(product))
        self.assertEqual(response.status_code, 200)
        return response.json()


class PublicAccessTests(CatalogueTests):
    """Ensure public access never grants admin operations or additional information."""

    def test_categories_are_unpaginated_database_labels_in_id_order(self):
        expected = [
            {"id": category.pk, "name": category.get_name_display()}
            for category in Category.objects.order_by("pk")
        ]
        self.assertTrue(expected)
        with self.assertNumQueries(1):
            response = self.client.get(CATEGORIES, {"page_size": 1})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected)

    def test_signed_in_session_sees_same_endpoints_as_guest(self):
        product = fixed()
        urls = [CATEGORIES, PRODUCTS, detail_url(product)]
        anonymous = [self.client.get(url).json() for url in urls]
        self.client.force_login(customer(1))
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 200)
        for url, expected in zip(urls, anonymous):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), expected)

    def test_all_routes_reject_writes_even_for_staff(self):
        product = fixed()
        for user in (None, customer(1), customer(2, is_staff=True)):
            if user:
                self.client.force_login(user)
            for url in (CATEGORIES, PRODUCTS, detail_url(product)):
                for method in ("post", "put", "patch", "delete"):
                    with self.subTest(url=url, method=method, user=user):
                        response = getattr(self.client, method)(url, {"name": "Edited"}, format="json")
                        self.assertEqual(response.status_code, 405)
        self.assertEqual(Product.objects.get().name, product.name)

    def test_get_does_not_update_inventory_rounds_or_bids(self):
        auction = live()
        place_bid(auction_id=auction.pk, bidder=customer(1), amount=150)
        models = (Product, ProductUnit, Auction, Bid)
        before = [list(model.objects.order_by("pk").values()) for model in models]
        with at(auction.end_time):
            self.grid()
            self.detail(auction.product_unit.product)
        self.assertEqual(before, [list(model.objects.order_by("pk").values()) for model in models])


class InventoryTests(CatalogueTests):
    """Check stock separately from immediate purchase and bidding eligibility."""

    def setUp(self):
        """Keep image checks and fixture writes independent of development uploads."""
        self.media = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(self.settings(MEDIA_ROOT=self.media))

    def test_empty_marketplace(self):
        self.assertEqual(self.grid(), {"count": 0, "next": None, "previous": None, "results": []})

    def test_fixed_price_grid_with_partial_stock(self):
        product = fixed(quantity=5)
        path = self.media / product.image.name
        path.parent.mkdir()
        Image.new("RGB", (1, 1)).save(path)
        for unit in product.units.order_by("pk")[:2]:
            unit.sold = True
            unit.save()
        self.assertEqual(self.detail(product)["image"], "http://testserver/media/products/guitar%20photo.jpg")
        self.assertEqual(self.grid()["results"], [{
            "id": product.pk, "name": product.name,
            "category": {"id": product.category_id, "name": "String Instruments"},
            "image": "http://testserver/media/products/guitar%20photo.jpg",
            "listing_type": "FIXED_PRICE", "price": "500.25", "current_bid": None,
            "available_quantity": 3, "is_available": True, "can_purchase": True,
            "auction": None, "created_at": product.created_at.isoformat().replace("+00:00", "Z"),
        }])

    def test_complete_fixed_price_detail(self):
        product = fixed(tags=["acoustic", "guitar"])
        self.assertEqual(self.detail(product), {
            **self.grid()["results"][0],
            "description": product.description, "specifications": product.specifications,
            "tags": ["acoustic", "guitar"],
            "updated_at": product.updated_at.isoformat().replace("+00:00", "Z"),
        })

    def test_missing_image_is_null(self):
        product = fixed()
        # The stored name alone does not guarantee that the file still exists.
        self.assertIsNone(self.grid()["results"][0]["image"])
        self.assertIsNone(self.detail(product)["image"])
        # An empty legacy value bypasses the admin's required upload check.
        Product.objects.filter(pk=product.pk).update(image="")
        self.assertIsNone(self.grid()["results"][0]["image"])
        self.assertIsNone(self.detail(product)["image"])

    def test_sold_out_and_zero_inventory_hidden_but_addressable(self):
        sold = fixed()
        sold.units.update(sold=True)
        empty = listing(ListingType.FIXED_PRICE)
        empty.save()
        self.assertEqual(self.ids(), [])
        for product in (sold, empty):
            detail = self.detail(product)
            self.assertEqual(detail["available_quantity"], 0)
            self.assertFalse(detail["is_available"])
            self.assertFalse(detail["can_purchase"])

    def test_paid_instrument_stays_off_market_after_stock_correction(self):
        product = fixed()
        buyer = customer(1)
        add_to_cart(user=buyer, product_id=product.pk)
        checkout_cart(user=buyer, outcome="SUCCESS")
        product.units.update(sold=False)
        self.assertEqual(self.ids(), [])
        self.assertFalse(self.detail(product)["can_purchase"])

    def test_unknown_product(self):
        self.assertEqual(self.client.get(f"{PRODUCTS}999999/").status_code, 404)


class AuctionTests(CatalogueTests):
    """Exercise public auction state through bids, worker transitions and payments."""

    def test_opening_price_is_not_an_accepted_bid(self):
        auction = live()
        item = self.grid()["results"][0]
        self.assertEqual(item["listing_type"], "AUCTION")
        self.assertIsNone(item["price"])
        self.assertIsNone(item["current_bid"])
        self.assertFalse(item["can_purchase"])
        self.assertEqual(item["auction"]["current_price"], "100.00")
        self.assertTrue(item["auction"]["can_bid"])
        self.assertFalse(item["auction"]["can_buy_now"])
        product = auction.product_unit.product
        self.assertIsNone(self.detail(product)["current_bid"])
        place_bid(auction_id=auction.pk, bidder=customer(1), amount=100)
        self.assertEqual(self.detail(product)["current_bid"], "100.00")
        self.assertEqual(self.grid()["results"][0]["current_bid"], "100.00")

    def test_hybrid_prices_and_buy_now_ceiling(self):
        auction = live(ListingType.AUCTION_BUY_NOW)
        buyer = customer(1)
        place_bid(auction_id=auction.pk, bidder=buyer, amount="220.25")
        item = self.grid()["results"][0]
        self.assertEqual(item["listing_type"], "AUCTION_BUY_NOW")
        self.assertEqual(item["price"], "500.00")
        self.assertEqual(item["current_bid"], "220.25")
        self.assertTrue(item["can_purchase"])
        self.assertTrue(item["auction"]["can_buy_now"])
        self.assertTrue(item["auction"]["can_bid"])
        for amount in (500, 550):
            place_bid(auction_id=auction.pk, bidder=buyer, amount=amount)
            detail = self.detail(auction.product_unit.product)
            self.assertFalse(detail["can_purchase"])
            self.assertFalse(detail["auction"]["can_buy_now"])
            self.assertTrue(detail["auction"]["can_bid"])

    def test_scheduled_visible_but_locked_until_worker_activation(self):
        auction = terms()
        product = listing(ListingType.AUCTION_BUY_NOW)
        save_product_with_stock(product, 1, auction=auction)
        item = self.grid()["results"][0]
        self.assertEqual(item["auction"]["status"], "SCHEDULED")
        self.assertTrue(item["is_available"])
        self.assertFalse(item["can_purchase"])
        self.assertFalse(item["auction"]["can_bid"])
        with at(auction.start_time):
            self.assertFalse(self.detail(product)["auction"]["can_bid"])
            advance_auction(auction.pk)
            self.assertTrue(self.detail(product)["auction"]["can_buy_now"])

    def test_exact_expiry_for_active_and_missed_scheduled_rounds(self):
        active = live(ListingType.AUCTION_BUY_NOW)
        missed = terms()
        save_product_with_stock(listing(), 1, auction=missed)
        for auction in (active, missed):
            with at(auction.end_time):
                product = auction.product_unit.product
                self.assertNotIn(product.pk, self.ids(sort="ending_soon"))
                detail = self.detail(product)
                self.assertEqual(detail["auction"]["status"], auction.status)
                self.assertTrue(detail["auction"]["is_expired"])
                self.assertFalse(detail["auction"]["can_bid"])
                self.assertFalse(detail["auction"]["can_buy_now"])
                self.assertFalse(detail["can_purchase"])

    def test_closed_unsold_and_cancelled_rounds(self):
        unsold = live()
        with at(unsold.end_time):
            advance_auction(unsold.pk)
        cancelled = live(ListingType.AUCTION_BUY_NOW)
        cancelled.status = AuctionStatus.CANCELLED
        cancelled.save()
        self.assertEqual(self.ids(), [])
        for auction, status in ((unsold, "UNSOLD"), (cancelled, "CANCELLED")):
            detail = self.detail(auction.product_unit.product)
            self.assertEqual(detail["available_quantity"], 1)
            self.assertEqual(detail["auction"]["status"], status)
            self.assertFalse(detail["can_purchase"])
            self.assertFalse(detail["auction"]["can_bid"])

    def test_reserved_then_sold_unit_and_winner_privacy(self):
        auction = live()
        buyer = customer(1)
        product = auction.product_unit.product
        place_bid(auction_id=auction.pk, bidder=buyer, amount=1000)
        with at(auction.end_time):
            advance_auction(auction.pk)
        for status in ("AWAITING_PAYMENT", "SOLD"):
            if status == "SOLD":
                pay_for_won_auction(user=buyer, auction_id=auction.pk, outcome="SUCCESS")
            self.assertEqual(self.ids(), [])
            data = self.detail(product)
            self.assertEqual(data["available_quantity"], 0)
            self.assertFalse(data["is_available"])
            self.assertFalse(data["can_purchase"])
            self.assertEqual(data["auction"]["status"], status)
            self.assertIs(data["auction"]["reserve_met"], True)
            self.assertFalse(data["auction"]["can_bid"])
            self.assertFalse(data["auction"]["can_buy_now"])
            self.assertNotIn("winner", str(data))
            self.assertNotIn(buyer.email, str(data))

    def test_public_terms_and_strict_field_allowlist_even_for_admin(self):
        auction = live()
        bidder = customer(1)
        place_bid(auction_id=auction.pk, bidder=bidder, amount="145.75")
        for user in (None, customer(2, is_staff=True, is_superuser=True)):
            if user:
                self.client.force_login(user)
            summary = self.grid()["results"][0]
            detail = self.detail(auction.product_unit.product)
            self.assertEqual(detail["auction"], {
                "id": auction.pk, "status": "ACTIVE", "is_expired": False,
                "start_time": auction.start_time.isoformat().replace("+00:00", "Z"),
                "end_time": auction.end_time.isoformat().replace("+00:00", "Z"),
                "starting_price": "100.00", "minimum_increment": "5.00",
                "reserve_price": "987.00", "reserve_met": False,
                "current_price": "145.75", "can_bid": True, "can_buy_now": False,
            })
            self.assertEqual(detail["current_bid"], "145.75")
            self.assertNotIn("reserve_price", summary["auction"])
            for data in (summary, detail):
                for private in ("bidder", "winner", bidder.email,
                                "permissions", "is_staff", "product_unit", "bids"):
                    self.assertNotIn(private, str(data))

    def test_highest_bid_is_independent_of_stale_price_and_latest_bid(self):
        auction = live()
        # Imported history can bypass place_bid, which rejects this mismatch.
        Bid.objects.create(auction=auction, bidder=customer(1), amount=180)
        Bid.objects.create(auction=auction, bidder=customer(2), amount=155)
        detail = self.detail(auction.product_unit.product)
        self.assertEqual(detail["current_bid"], "180.00")
        self.assertFalse(detail["auction"]["can_bid"])

    def test_only_current_round_supplies_price_bid_and_grid_row(self):
        old = live()
        product = old.product_unit.product
        place_bid(auction_id=old.pk, bidder=customer(1), amount=800)
        old.status = AuctionStatus.CANCELLED
        old.save()
        new = terms(starting_price=150, reserve_price=200)
        save_product_with_stock(product, 0, auction=new)
        other = fixed(price=300)
        self.assertEqual(self.ids(sort="price"), [product.pk, other.pk])
        item = self.detail(product)
        self.assertEqual(item["auction"]["id"], new.pk)
        self.assertEqual(item["auction"]["current_price"], "150.00")
        self.assertIsNone(item["current_bid"])
        self.assertEqual(self.grid()["count"], 2)

    def test_conversion_to_fixed_price_ignores_auction_history(self):
        auction = live()
        auction.status = AuctionStatus.CANCELLED
        auction.save()
        product = auction.product_unit.product
        product.listing_type = ListingType.FIXED_PRICE
        product.price = 650
        product.save()
        self.assertIsNone(self.grid()["results"][0]["auction"])
        self.assertIsNone(self.detail(product)["auction"])

    def test_detail_falls_back_to_most_recent_closed_round(self):
        old = live()
        old.status = AuctionStatus.CANCELLED
        old.save()
        product = old.product_unit.product
        new = terms()
        save_product_with_stock(product, 0, auction=new)
        with at(new.end_time):
            advance_auction(new.pk)
        self.assertEqual(self.ids(), [])
        detail = self.detail(product)
        self.assertEqual(detail["auction"]["id"], new.pk)
        self.assertEqual(detail["auction"]["status"], "UNSOLD")


class SearchTests(CatalogueTests):
    """Exercise text matches across related fields and exact category filtering."""

    @classmethod
    def setUpTestData(cls):
        """Include a name shared between categories and an unrelated product."""
        cls.wind = Category.objects.get(name=CategoryName.WIND)
        cls.guitar = fixed()
        cls.recorder = fixed("Yamaha recorder", category=cls.wind, description="Soprano")
        cls.flute = fixed("Flute", category=cls.wind, description="Silver")

    def test_case_insensitive_trimmed_name(self):
        self.assertEqual(self.ids(search="  yAmAhA  "), [self.recorder.pk, self.guitar.pk])

    def test_description(self):
        self.assertEqual(self.ids(search="ACOUSTIC"), [self.guitar.pk])

    def test_category_display_name(self):
        self.assertEqual(self.ids(search="wind instruments"), [self.flute.pk, self.recorder.pk])
        self.assertEqual(self.ids(search="string"), [self.guitar.pk])

    def test_blank_and_unmatched_search(self):
        for search in ("", "   "):
            self.assertEqual(self.grid(search=search), self.grid())
        self.assertEqual(self.ids(search="harpsichord"), [])

    def test_filter_with_and_without_search(self):
        self.assertEqual(self.ids(category=self.wind.pk), [self.flute.pk, self.recorder.pk])
        self.assertEqual(self.ids(category=self.wind.pk, search="yamaha"), [self.recorder.pk])
        self.assertEqual(self.ids(category=999999), [])

    def test_malformed_categories(self):
        for value in ("", "invalid", "1.0", "-1", "0", "1_0", str(2**63), "9" * 30):
            with self.subTest(value=value):
                response = self.client.get(PRODUCTS, {"category": value})
                self.assertEqual(response.status_code, 400)
                self.assertIn("category", response.json())


class SortingTests(CatalogueTests):
    """Verify PostgreSQL ordering across listing types, price ties and deadlines."""

    def test_bid_opening_and_purchase_prices_in_both_directions(self):
        hybrid = live(ListingType.AUCTION_BUY_NOW)
        pure = live(opening=200)
        guitar = fixed(price="250.01")
        place_bid(auction_id=hybrid.pk, bidder=customer(1), amount="250.00")
        expected = [pure.product_unit.product_id, hybrid.product_unit.product_id, guitar.pk]
        self.assertEqual(self.ids(sort="price"), expected)
        self.assertEqual(self.ids(sort="-price"), expected[::-1])

    def test_stable_price_ties_across_pages(self):
        products = [fixed().pk for _ in range(4)]
        for sort in ("price", "-price"):
            first = self.ids(sort=sort, page_size=2)
            second = self.ids(sort=sort, page_size=2, page=2)
            self.assertEqual(first + second, products)

    def test_default_and_explicit_newest_with_equal_timestamps(self):
        first, second, older = fixed(), fixed(), fixed()
        Product.objects.filter(pk=second.pk).update(created_at=first.created_at)
        Product.objects.filter(pk=older.pk).update(created_at=first.created_at - timedelta(days=1))
        expected = [second.pk, first.pk, older.pk]
        self.assertEqual(self.ids(), expected)
        self.assertEqual(self.ids(sort="newest"), expected)

    def test_ending_soon_prioritizes_live_rounds_and_uses_extended_deadline(self):
        now = timezone.now()
        guitar = fixed()
        scheduled = listing()
        save_product_with_stock(scheduled, 1, auction=terms())
        later = live(end=now + timedelta(minutes=2))
        early = live(end=now + timedelta(minutes=1))
        tail = [guitar.pk, scheduled.pk]
        first, second = early.product_unit.product_id, later.product_unit.product_id
        with at(now):
            self.assertEqual(self.ids(sort="ending_soon"), [first, second, *tail])
            place_bid(auction_id=early.pk, bidder=customer(1), amount=100)
            self.assertEqual(self.ids(sort="ending_soon"), [second, first, *tail])
            extended = self.detail(early.product_unit.product)["auction"]["end_time"]
            self.assertEqual(extended, (now + timedelta(minutes=3)).isoformat().replace("+00:00", "Z"))

    def test_unsupported_sort(self):
        for sort in ("", "oldest", "reserve_price", "-created_at"):
            response = self.client.get(PRODUCTS, {"sort": sort})
            self.assertEqual(response.status_code, 400)
            self.assertIn("sort", response.json())


class PaginationTests(CatalogueTests):
    """Verify DRF's page boundaries, navigation and preservation of filters."""

    @classmethod
    def setUpTestData(cls):
        """Create enough isolated listings to cross even the largest page."""
        cls.products = [fixed(price=price) for price in range(1, 53)]

    def test_default_page_and_last_page(self):
        page = self.grid()
        self.assertEqual(page["count"], 52)
        self.assertEqual(len(page["results"]), 12)
        self.assertIsNone(page["previous"])
        self.assertIn("page=2", page["next"])
        last = self.grid(page=5)
        self.assertEqual(len(last["results"]), 4)
        self.assertIn("page=4", last["previous"])
        self.assertIsNone(last["next"])

    def test_custom_size_and_upper_bound(self):
        self.assertEqual(len(self.ids(page_size=3)), 3)
        self.assertEqual(len(self.ids(page_size=1000)), 50)
        self.assertEqual(len(self.ids(page_size=1000, page=2)), 2)
        self.assertEqual(len(self.ids(page_size="bad")), 12)

    def test_invalid_page(self):
        for page in ("invalid", -1, 0, 6):
            self.assertEqual(self.client.get(PRODUCTS, {"page": page}).status_code, 404)

    def test_combined_parameters_and_links(self):
        fixed("Other", price="0.25")
        fixed(category=Category.objects.get(name=CategoryName.WIND), price="0.50")
        params = {
            "category": self.products[0].category_id, "search": "yamaha",
            "sort": "price", "page_size": 5,
        }
        page = self.grid(**params, page=2)
        self.assertEqual(page["count"], 52)
        self.assertEqual([item["id"] for item in page["results"]], [p.pk for p in self.products[5:10]])
        for link in ("previous", "next"):
            query = parse_qs(urlsplit(page[link]).query)
            for key, value in params.items():
                self.assertEqual(query[key], [str(value)])


class QueryCountTests(CatalogueTests):
    """Count the complete anonymous request including pagination and serialization."""

    def test_fixed_grid_and_detail(self):
        product = fixed(quantity=5)
        with self.assertNumQueries(2):
            self.assertEqual(self.ids(), [product.pk])
        for _ in range(11):
            fixed(quantity=3)
        with self.assertNumQueries(2):
            self.assertEqual(len(self.ids()), 12)
        with self.assertNumQueries(1):
            self.detail(product)

    def test_auction_grid_and_detail_with_multiple_bids(self):
        bidder = customer(1)
        auction = live()
        product = auction.product_unit.product
        place_bid(auction_id=auction.pk, bidder=bidder, amount=100)
        with self.assertNumQueries(3):
            self.assertEqual(self.ids(sort="price"), [product.pk])
        for _ in range(10):
            other = live(ListingType.AUCTION_BUY_NOW)
            for amount in (100, 120):
                place_bid(auction_id=other.pk, bidder=bidder, amount=amount)
        fixed(quantity=5)
        for sort in ("newest", "price", "-price", "ending_soon"):
            with self.subTest(sort=sort), self.assertNumQueries(3):
                self.assertEqual(len(self.ids(sort=sort, search="string")), 12)
        with self.assertNumQueries(2):
            self.assertEqual(self.detail(product)["current_bid"], "100.00")
