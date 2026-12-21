# Decode a tiny GIF in memory and store test uploads in a temporary media directory.
from base64 import b64decode
from datetime import timedelta
from tempfile import TemporaryDirectory

# Check admin registration and grant specific permissions to ordinary staff accounts.
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
# Submit an actual file through the test client using named admin routes.
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

# Compare the saved auction and inventory rows with the submitted product form.
from auctions.models import Auction, AuctionStatus

from .models import Category, CategoryName, ListingType, Product, ProductUnit
# Test the configured stock limit without duplicating its default value.
from .services import stock_limit


class CatalogueAdminTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.manager = User.objects.create_superuser(
            email="manager@example.com", first_name="Sam", last_name="Lee"
        )
        cls.customer = User.objects.create_user(
            email="music@example.com", first_name="Alex", last_name="Shah"
        )
        cls.category = Category.objects.get(name=CategoryName.STRING)

    def setUp(self):
        self.client.force_login(self.manager)
        media = TemporaryDirectory()
        self.addCleanup(media.cleanup)
        self.enterContext(self.settings(MEDIA_ROOT=media.name))
        self.products_url = reverse("admin:catalogue_product_changelist")
        self.add_url = reverse("admin:catalogue_product_add")
        start = timezone.now().replace(microsecond=0) + timedelta(days=1)
        self.terms = {
            "starting_price": "100", "reserve_price": "250", "minimum_increment": "10",
            "start_time": start.strftime("%Y-%m-%dT%H:%M:%S"),
            "end_time": (start + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S"),
        }

    def submit(self, product=None, **changes):
        # Exercise a real image upload on creation. Edits keep the same image.
        data = {
            "name": product.name if product else "Yamaha F310",
            "category": self.category.pk,
            "description": "Six strings",
            "specifications": '{"strings": 6}',
            "price": str(product.price) if product and product.price else "8500.00",
            "listing_type": product.listing_type if product else ListingType.FIXED_PRICE,
        }
        if "_continue" not in changes:
            data["_save"] = "Save"
        if product:
            url = reverse("admin:catalogue_product_change", args=[product.pk])
        else:
            url = self.add_url
            data["image"] = SimpleUploadedFile(
                "guitar.gif",
                b64decode("R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw=="),
                content_type="image/gif",
            )
        return self.client.post(url, {**data, **changes})

    def make_product(self, name="Yamaha F310", category=None, listing_type=ListingType.FIXED_PRICE):
        return Product.objects.create(
            category=category or self.category,
            name=name,
            description="Demo",
            price=None if listing_type == ListingType.AUCTION else "500.00",
            listing_type=listing_type,
            image="products/instrument.jpg",
        )

    def test_delete_product_with_units_and_unbid_round(self):
        self.submit(listing_type=ListingType.AUCTION, **self.terms)
        product = Product.objects.get()
        url = reverse("admin:catalogue_product_delete", args=[product.pk])
        self.assertRedirects(self.client.post(url, {"post": "yes"}), self.products_url)
        self.assertFalse(Auction.objects.exists())
        self.assertFalse(ProductUnit.objects.exists())
        self.assertFalse(Product.objects.exists())

    def test_migrated_categories_are_visible_and_read_only(self):
        self.assertCountEqual(
            Category.objects.values_list("name", flat=True),
            ["STRING", "PERCUSSION", "KEYBOARD", "WIND"],
        )
        response = self.client.get(reverse("admin:catalogue_category_changelist"))
        for label in CategoryName.labels:
            self.assertContains(response, label)
        for action in ("add", "change", "delete"):
            with self.subTest(action=action):
                args = [] if action == "add" else [self.category.pk]
                url = reverse(f"admin:catalogue_category_{action}", args=args)
                self.assertEqual(self.client.post(url, {"name": "WIND"}).status_code, 403)

    def test_regular_user_cannot_access_catalogue_admin(self):
        self.client.force_login(self.customer)
        for model in ("category", "product", "productunit"):
            url = reverse(f"admin:catalogue_{model}_changelist")
            self.assertRedirects(self.client.get(url), f"{reverse('admin:login')}?next={url}")

    def test_staff_access_requires_catalogue_permissions(self):
        staff = get_user_model().objects.create_user(
            email="staff@example.com", first_name="Sam", last_name="Lee", is_staff=True
        )
        self.client.force_login(staff)
        product = self.make_product()
        unit = ProductUnit.objects.create(product=product)
        for model, obj in (("product", product), ("productunit", unit)):
            for action in ("add", "change", "delete"):
                with self.subTest(model=model, action=action):
                    args = [] if action == "add" else [obj.pk]
                    url = reverse(f"admin:catalogue_{model}_{action}", args=args)
                    self.assertEqual(self.client.post(url, {}).status_code, 403)

        # Grant only product editing. Unit management still needs its own permission.
        staff.user_permissions.add(
            Permission.objects.get(content_type__app_label="catalogue", codename="change_product")
        )
        product_url = reverse("admin:catalogue_product_change", args=[product.pk])
        self.assertNotContains(self.client.get(product_url), 'name="add_stock"')
        self.assertEqual(self.client.get(reverse("admin:catalogue_productunit_add")).status_code, 403)
        self.assertEqual(self.submit(product, add_stock=10).status_code, 200)
        self.assertEqual(product.units.count(), 1)
        self.assertRedirects(self.submit(product, name="Updated"), self.products_url)
        staff.user_permissions.add(
            Permission.objects.get(content_type__app_label="catalogue", codename="add_product")
        )
        self.assertEqual(self.submit(initial_quantity=3).status_code, 403)
        staff.user_permissions.add(
            Permission.objects.get(content_type__app_label="catalogue", codename="add_productunit")
        )
        self.assertRedirects(self.submit(product, add_stock=2), self.products_url)
        self.assertEqual(product.units.count(), 3)
        self.assertRedirects(self.submit(initial_quantity=2), self.products_url)
        self.assertEqual(ProductUnit.objects.count(), 5)

    def test_stock_fields_and_default_quantity(self):
        form = self.client.get(self.add_url).context["adminform"].form
        self.assertNotIn("seller", form.fields)
        self.assertNotIn("add_stock", form.fields)
        self.assertEqual(form["initial_quantity"].value(), 1)
        self.assertRedirects(self.submit(), self.products_url)
        product = Product.objects.get()
        self.assertEqual(product.available_units, 1)
        self.assertFalse(Auction.objects.exists())
        page = self.client.get(reverse("admin:catalogue_product_change", args=[product.pk]))
        form = page.context["adminform"].form
        self.assertEqual(form["add_stock"].value(), 0)
        for label in ("Total units", "Sold units", "Available units"):
            self.assertContains(page, label)
        for field in ("seller", "initial_quantity", "total_units", "sold_units", "stock",
                      "available_units", "created_at", "updated_at"):
            self.assertNotIn(field, form.fields)

    def test_create_and_edit_listing_with_image(self):
        self.assertRedirects(self.submit(initial_quantity=5), self.products_url)
        product = Product.objects.get()
        self.assertEqual(product.category, self.category)
        self.assertEqual(product.specifications, {"strings": 6})
        self.assertEqual(product.image.url, "/media/products/guitar.gif")
        self.assertTrue(product.image.storage.exists(product.image.name))
        self.assertEqual(product.units.count(), 5)
        self.assertFalse(product.units.filter(sold=True).exists())
        original = list(product.units.order_by("pk").values_list("pk", flat=True))
        for changes in ({"name": "Yamaha F310 Natural"}, {"price": "9000.00"},
                        {"add_stock": 0}, {"add_stock": ""}, {}):
            self.assertRedirects(self.submit(product, **changes), self.products_url)
            product.refresh_from_db()
            self.assertEqual(list(product.units.order_by("pk").values_list("pk", flat=True)), original)
            self.assertEqual(product.image.name, "products/guitar.gif")
            if "price" in changes:
                self.assertEqual(product.price, 9000)
        self.assertEqual(product.name, "Yamaha F310 Natural")

    def test_invalid_initial_quantity_or_details_create_nothing(self):
        for value in ("", 0, -1, "2.5", "2.0", "invalid", stock_limit() + 1):
            with self.subTest(value=value):
                page = self.submit(initial_quantity=value)
                self.assertIn("initial_quantity", page.context["adminform"].form.errors)
        for changes in ({"price": 0}, {"add_stock": 3}, {"specifications": "invalid"}):
            self.assertEqual(self.submit(initial_quantity=5, **changes).status_code, 200)
        self.assertFalse(Product.objects.exists())
        self.assertFalse(ProductUnit.objects.exists())

    def test_invalid_stock_or_forged_initial_quantity_cannot_change_product(self):
        product = self.make_product()
        for value in (-1, "1.5", "3.0", "invalid", stock_limit() + 1):
            with self.subTest(value=value):
                page = self.submit(product, name="Invalid", add_stock=value)
                self.assertIn("add_stock", page.context["adminform"].form.errors)
        self.assertEqual(self.submit(product, name="Invalid", initial_quantity=5).status_code, 200)
        product.refresh_from_db()
        self.assertEqual(product.name, "Yamaha F310")
        self.assertEqual(product.units.count(), 0)

    def test_units_are_read_only_except_for_sold_status(self):
        first = self.make_product()
        second = self.make_product()
        unit = ProductUnit.objects.create(product=first)
        ProductUnit.objects.create(product=second)
        page = self.client.get(reverse("admin:catalogue_productunit_changelist"))
        for product in (first, second):
            self.assertContains(page, f"Yamaha F310 (#{product.pk})")
        add = reverse("admin:catalogue_productunit_add")
        delete = reverse("admin:catalogue_productunit_delete", args=[unit.pk])
        edit = reverse("admin:catalogue_productunit_change", args=[unit.pk])
        self.assertEqual(self.client.post(add, {"product": first.pk}).status_code, 403)
        self.assertEqual(self.client.post(delete, {"post": "yes"}).status_code, 403)
        self.assertNotIn("product", self.client.get(edit).context["adminform"].form.fields)
        self.client.post(edit, {"product": second.pk, "sold": "on", "_save": "Save"})
        unit.refresh_from_db()
        self.assertEqual(unit.product, first)
        self.assertTrue(unit.sold)
        self.assertEqual(ProductUnit.objects.count(), 2)

    def test_restock_preserves_sold_units_and_resets_after_redirect(self):
        self.assertRedirects(self.submit(initial_quantity=5), self.products_url)
        product = Product.objects.get()
        self.assertEqual(product.available_units, 5)
        original = list(product.units.order_by("pk").values_list("pk", flat=True))
        for pk in original[:2]:
            url = reverse("admin:catalogue_productunit_change", args=[pk])
            response = self.client.post(url, {"sold": "on", "_save": "Save"})
            self.assertRedirects(response, reverse("admin:catalogue_productunit_changelist"))
        self.assertEqual(product.available_units, 3)
        response = self.submit(product, add_stock=10, _continue="Save and continue editing")
        edit = reverse("admin:catalogue_product_change", args=[product.pk])
        self.assertRedirects(response, edit)
        for _ in range(2):
            form = self.client.get(edit).context["adminform"].form
            self.assertEqual(form["add_stock"].value(), 0)
        self.assertEqual(product.units.count(), 15)
        self.assertEqual(product.units.filter(pk__in=original).count(), 5)
        self.assertCountEqual(product.units.filter(sold=True).values_list("pk", flat=True), original[:2])
        self.assertEqual(product.available_units, 13)
        page = self.client.get(self.products_url)
        for field, count in (("total_units", 15), ("sold_units", 2), ("stock", 13)):
            self.assertContains(page, f'<td class="field-{field}">{count}</td>', html=True)

    def test_restock_makes_sold_out_product_available(self):
        product = self.make_product()
        unit = ProductUnit.objects.create(product=product)
        self.assertTrue(product.is_available)
        unit.sold = True
        unit.save()
        self.assertFalse(product.is_available)
        self.assertFalse(Product.objects.available().exists())
        self.assertRedirects(self.submit(product, add_stock=2), self.products_url)
        self.assertEqual(product.available_units, 2)
        self.assertTrue(product.is_available)
        self.assertEqual(list(Product.objects.available()), [product])

    def test_inventory_counts_for_multiple_products_use_one_query(self):
        first = self.make_product()
        self.make_product()
        ProductUnit.objects.create(product=first, sold=True)
        ProductUnit.objects.create(product=first)
        model_admin = admin.site.get_model_admin(Product)
        with self.assertNumQueries(1):
            products = model_admin.get_queryset(None).order_by("pk")
            self.assertEqual([
                (model_admin.total_units(p), model_admin.sold_units(p), model_admin.stock(p))
                for p in products
            ], [(2, 1, 1), (0, 0, 0)])

    def test_search_products_and_units_by_product_name(self):
        product = self.make_product()
        unit = ProductUnit.objects.create(product=product)
        ProductUnit.objects.create(product=self.make_product(name="Violin"))
        for model, expected in (("product", product), ("productunit", unit)):
            with self.subTest(model=model):
                url = reverse(f"admin:catalogue_{model}_changelist")
                response = self.client.get(url, {"q": "YAMAHA"})
                self.assertEqual(list(response.context["cl"].result_list), [expected])

    def test_category_listing_type_and_unit_filters(self):
        keyboard = Category.objects.get(name=CategoryName.KEYBOARD)
        guitar = self.make_product()
        piano = self.make_product("Piano", keyboard, ListingType.AUCTION)
        unsold = ProductUnit.objects.create(product=guitar)
        sold = ProductUnit.objects.create(product=piano, sold=True)
        for model, filters, expected in (
            ("product", {"category__id__exact": keyboard.pk}, piano),
            ("product", {"listing_type__exact": ListingType.FIXED_PRICE}, guitar),
            ("productunit", {"product__category__id__exact": keyboard.pk}, sold),
            ("productunit", {"sold__exact": "0"}, unsold),
        ):
            with self.subTest(model=model, filters=filters):
                url = reverse(f"admin:catalogue_{model}_changelist")
                response = self.client.get(url, filters)
                self.assertEqual(list(response.context["cl"].result_list), [expected])

    def test_auction_creation_edits_and_forged_stock(self):
        for kind in (ListingType.AUCTION, ListingType.AUCTION_BUY_NOW):
            with self.subTest(kind=kind):
                invalid = self.submit(listing_type=kind, initial_quantity=2, **self.terms)
                self.assertIn("initial_quantity", invalid.context["adminform"].form.errors)
                self.assertFalse(Product.objects.filter(listing_type=kind).exists())
                self.assertRedirects(self.submit(listing_type=kind, **self.terms), self.products_url)
                product = Product.objects.get(listing_type=kind)
                self.assertEqual(product.price, None if kind == ListingType.AUCTION else 8500)
                unit = product.units.get()
                auction = unit.auctions.get()
                self.assertEqual(auction.current_price, 100)
                self.assertIsNone(auction.winner)
                self.assertEqual(auction.status, AuctionStatus.SCHEDULED)
                self.assertFalse(unit.sold)
                edit = reverse("admin:catalogue_product_change", args=[product.pk])
                fields = self.client.get(edit).context["adminform"].form.fields
                self.assertNotIn("initial_quantity", fields)
                self.assertNotIn("add_stock", fields)
                self.assertRedirects(self.submit(product, name="Edited"), self.products_url)
                auction.status = AuctionStatus.SOLD
                auction.save()
                unit.sold = True
                unit.save()
                self.assertRedirects(self.submit(product, name="Edited"), self.products_url)
                for changes in ({"add_stock": 1}, {"initial_quantity": 1},
                                {"listing_type": ListingType.FIXED_PRICE, "add_stock": 1}):
                    self.assertEqual(self.submit(product, **changes).status_code, 200)
                product.refresh_from_db()
                self.assertEqual(product.listing_type, kind)
                self.assertEqual(product.units.get().pk, unit.pk)
                self.assertEqual(product.available_units, 0)

    def test_changing_listing_type_cannot_bypass_stock_rules(self):
        product = self.make_product()
        empty = self.submit(product, listing_type=ListingType.AUCTION)
        self.assertContains(empty, "Add one unit and save before switching to an auction.")
        self.assertFalse(product.units.exists())
        unit = ProductUnit.objects.create(product=product, sold=True)
        for kind in (ListingType.AUCTION, ListingType.AUCTION_BUY_NOW):
            response = self.submit(product, listing_type=kind, add_stock=1)
            self.assertIn("add_stock", response.context["adminform"].form.errors)
        sold = self.submit(product, listing_type=ListingType.AUCTION, **self.terms)
        self.assertContains(sold, "A sold instrument cannot be auctioned.")
        unit.sold = False
        unit.save()
        response = self.submit(product, listing_type=ListingType.AUCTION, **self.terms)
        self.assertRedirects(response, self.products_url)
        product.refresh_from_db()
        self.assertEqual(product.units.get().pk, unit.pk)
        self.assertContains(self.submit(product, listing_type=ListingType.FIXED_PRICE),
                            "Cannot switch listing type")
        auction = unit.auctions.get()
        auction.status = AuctionStatus.CANCELLED
        auction.save()
        self.assertRedirects(self.submit(product, listing_type=ListingType.FIXED_PRICE), self.products_url)
        product.refresh_from_db()
        self.assertRedirects(self.submit(product, add_stock=1), self.products_url)
        page = self.submit(product, listing_type=ListingType.AUCTION)
        self.assertContains(page, "An auction can have at most one unit.")
        self.assertEqual(product.units.count(), 2)

    def test_admin_rejects_missing_or_invalid_auction_configuration(self):
        for changes, field in (
            ({"starting_price": ""}, "starting_price"),
            ({"starting_price": "0"}, "starting_price"),
            ({"reserve_price": "99"}, "reserve_price"),
            ({"minimum_increment": "-1"}, "minimum_increment"),
            ({"start_time": "invalid"}, "start_time"),
            ({"end_time": self.terms["start_time"]}, "end_time"),
        ):
            with self.subTest(field=field):
                response = self.submit(listing_type=ListingType.AUCTION, **{**self.terms, **changes})
                self.assertIn(field, response.context["adminform"].form.errors)
        for kind in (ListingType.FIXED_PRICE, ListingType.AUCTION_BUY_NOW):
            data = self.terms if kind == ListingType.AUCTION_BUY_NOW else {}
            response = self.submit(listing_type=kind, price="", **data)
            self.assertIn("price", response.context["adminform"].form.errors)
        self.assertContains(self.submit(**self.terms), "Fixed-price products cannot have auction terms.")
        self.assertFalse(Product.objects.exists())
        self.assertFalse(ProductUnit.objects.exists())
        self.assertFalse(Auction.objects.exists())

    def test_admin_edits_scheduled_terms_and_locks_active_auction(self):
        kind = ListingType.AUCTION_BUY_NOW
        self.assertRedirects(self.submit(listing_type=kind, **self.terms), self.products_url)
        product = Product.objects.get()
        auction = Auction.objects.get()
        url = reverse("admin:catalogue_product_change", args=[product.pk])
        page = self.client.get(url)
        self.assertContains(page, 'type="datetime-local"')
        self.assertContains(page, self.terms["start_time"])
        changes = {**self.terms, "starting_price": "200", "minimum_increment": "15"}
        self.assertRedirects(self.submit(product, **changes), self.products_url)
        auction.refresh_from_db()
        self.assertEqual(auction.starting_price, 200)
        self.assertEqual(auction.current_price, 200)
        self.assertEqual(auction.minimum_increment, 15)
        self.assertEqual(Auction.objects.count(), 1)
        auction.status = AuctionStatus.ACTIVE
        auction.save()
        self.assertTrue(self.client.get(url).context["adminform"].form.fields["start_time"].disabled)
        self.assertContains(self.submit(product, **self.terms), "This auction is locked.")
        self.assertContains(self.submit(product, price=600), "Buy Now price is locked")
        self.assertRedirects(self.submit(product, name="Edited"), self.products_url)
        auction.refresh_from_db()
        self.assertEqual(auction.starting_price, 200)
        self.assertEqual(auction.status, AuctionStatus.ACTIVE)

    def test_expired_auction_is_rejected_before_creating_stock(self):
        yesterday = timezone.now() - timedelta(days=1)
        expired = {
            **self.terms,
            "start_time": (yesterday - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S"),
            "end_time": yesterday.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        for kind in (ListingType.AUCTION, ListingType.AUCTION_BUY_NOW):
            with self.subTest(kind=kind):
                response = self.submit(listing_type=kind, **expired)
                self.assertContains(response, "Choose a start time in the future")
        self.assertFalse(Product.objects.exists())
        self.assertFalse(ProductUnit.objects.exists())
        self.assertFalse(Auction.objects.exists())

    def test_historical_auctions_are_visible_and_read_only(self):
        self.assertRedirects(self.submit(listing_type=ListingType.AUCTION, **self.terms), self.products_url)
        product = Product.objects.get()
        auction = Auction.objects.get()
        auction.status = AuctionStatus.UNSOLD
        auction.save()
        self.assertRedirects(self.submit(product, **self.terms), self.products_url)
        self.assertEqual(product.units.get().auctions.count(), 2)
        page = self.client.get(reverse("admin:auctions_auction_changelist"))
        self.assertContains(page, "Unsold")
        self.assertContains(page, "Scheduled")
        for action in ("add", "change", "delete"):
            args = [] if action == "add" else [auction.pk]
            url = reverse(f"admin:auctions_auction_{action}", args=args)
            if action == "change":
                self.assertEqual(self.client.get(url).status_code, 200)
            self.assertEqual(self.client.post(url, {}).status_code, 403)

    def test_product_permissions_do_not_grant_auction_management(self):
        staff = get_user_model().objects.create_user(
            email="clerk@example.com", first_name="Lee", last_name="Smith", is_staff=True
        )
        staff.user_permissions.add(*Permission.objects.filter(
            content_type__app_label="catalogue",
            codename__in=["add_product", "change_product", "add_productunit"],
        ))
        self.client.force_login(staff)
        kind = ListingType.AUCTION
        self.assertEqual(self.submit(listing_type=kind, **self.terms).status_code, 403)
        self.assertFalse(Product.objects.exists())
        staff.user_permissions.add(Permission.objects.get(codename="add_auction"))
        self.assertRedirects(self.submit(listing_type=kind, **self.terms), self.products_url)
        product = Product.objects.get()
        changed = {**self.terms, "starting_price": "123"}
        self.assertEqual(self.submit(product, **changed).status_code, 403)
        self.assertEqual(Auction.objects.get().starting_price, 100)

    def test_read_only_staff_can_view_the_product_without_auction_controls(self):
        self.assertRedirects(self.submit(listing_type=ListingType.AUCTION, **self.terms), self.products_url)
        staff = get_user_model().objects.create_user(
            email="reader@example.com", first_name="Lee", last_name="Smith", is_staff=True
        )
        staff.user_permissions.add(Permission.objects.get(codename="view_product"))
        self.client.force_login(staff)
        url = reverse("admin:catalogue_product_change", args=[Product.objects.get().pk])
        page = self.client.get(url)
        self.assertContains(page, "Yamaha F310")
        self.assertNotContains(page, 'name="reserve_price"')
        self.assertEqual(self.client.post(url, self.terms).status_code, 403)

    def test_product_editor_cannot_read_reserve_or_change_buy_now_price(self):
        self.assertRedirects(
            self.submit(listing_type=ListingType.AUCTION_BUY_NOW, **self.terms), self.products_url
        )
        product = Product.objects.get()
        url = reverse("admin:catalogue_product_change", args=[product.pk])
        editor = get_user_model().objects.create_user(
            email="editor@example.com", first_name="Kim", last_name="Lee", is_staff=True
        )
        editor.user_permissions.add(Permission.objects.get(codename="change_product"))
        self.client.force_login(editor)
        page = self.client.get(url)
        self.assertNotContains(page, "reserve_price")
        self.assertNotContains(page, "Auction configuration")
        form = page.context["adminform"].form
        self.assertNotIn("reserve_price", form.fields)
        self.assertTrue(form.fields["price"].disabled)
        self.assertEqual(self.submit(product, **self.terms).status_code, 403)
        self.assertRedirects(self.submit(product, price="50", name="Updated"), self.products_url)
        product.refresh_from_db()
        self.assertEqual(product.price, 8500)
        self.assertEqual(product.name, "Updated")
        self.assertEqual(Auction.objects.get().reserve_price, 250)

        editor.user_permissions.add(Permission.objects.get(codename="change_auction"))
        self.assertContains(self.client.get(url), 'name="reserve_price"')
        changed = {**self.terms, "reserve_price": "300"}
        self.assertRedirects(self.submit(product, price="9000", **changed), self.products_url)
        product.refresh_from_db()
        self.assertEqual(product.price, 9000)
        self.assertEqual(Auction.objects.get().reserve_price, 300)
