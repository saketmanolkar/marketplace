from base64 import b64decode
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from .models import Category, CategoryName, ListingType, Product, ProductUnit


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

    def make_product(self, name="Yamaha F310", category=None, listing_type=ListingType.FIXED_PRICE):
        return Product.objects.create(
            category=category or self.category,
            name=name,
            description="Demo",
            price="500.00",
            listing_type=listing_type,
            image="products/instrument.jpg",
        )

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
        self.assertEqual(self.client.get(product_url).status_code, 200)
        self.assertEqual(self.client.get(reverse("admin:catalogue_productunit_add")).status_code, 403)

    def test_create_and_edit_listing_with_image(self):
        # A one-pixel GIF exercises the real image field without leaving uploads behind.
        image = SimpleUploadedFile(
            "guitar.gif",
            b64decode("R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw=="),
            content_type="image/gif",
        )
        products_url = reverse("admin:catalogue_product_changelist")
        add_url = reverse("admin:catalogue_product_add")
        self.assertNotIn("seller", self.client.get(add_url).context["adminform"].form.fields)
        data = {
            "name": "Acoustic guitar",
            "category": self.category.pk,
            "description": "Six strings",
            "specifications": '{"strings": 6}',
            "price": "8500.00",
            "listing_type": ListingType.FIXED_PRICE,
            "_save": "Save",
        }
        with TemporaryDirectory() as media, self.settings(MEDIA_ROOT=media):
            response = self.client.post(add_url, {**data, "image": image})
            self.assertRedirects(response, products_url)
            product = Product.objects.get()
            self.assertEqual(product.category, self.category)
            self.assertEqual(product.specifications, {"strings": 6})
            self.assertEqual(product.image.url, "/media/products/guitar.gif")
            self.assertTrue(product.image.storage.exists(product.image.name))
            change_url = reverse("admin:catalogue_product_change", args=[product.pk])
            form = self.client.get(change_url).context["adminform"].form
            for field in ("seller", "available_units", "created_at", "updated_at"):
                self.assertNotIn(field, form.fields)
            response = self.client.post(change_url, {**data, "name": "Yamaha F310"})
            self.assertRedirects(response, products_url)
            product.refresh_from_db()
            self.assertEqual(product.name, "Yamaha F310")
            self.assertEqual(product.image.name, "products/guitar.gif")

    def test_unit_dropdown_distinguishes_products_with_identical_names(self):
        products = [self.make_product(), self.make_product()]
        page = self.client.get(reverse("admin:catalogue_productunit_add"))
        for product in products:
            self.assertContains(page, f"Yamaha F310 (#{product.pk})")

    def test_manage_units_and_display_available_inventory(self):
        product = self.make_product()
        add_url = reverse("admin:catalogue_productunit_add")
        units_url = reverse("admin:catalogue_productunit_changelist")
        for _ in range(2):
            response = self.client.post(add_url, {"product": product.pk, "_save": "Save"})
            self.assertRedirects(response, units_url)
        self.assertEqual(product.available_units, 2)
        self.assertTrue(product.is_available)
        self.assertEqual(list(Product.objects.available()), [product])

        unit = product.units.first()
        response = self.client.post(
            reverse("admin:catalogue_productunit_change", args=[unit.pk]),
            {"product": product.pk, "sold": "on", "_save": "Save"},
        )
        self.assertRedirects(response, units_url)
        self.assertEqual(product.available_units, 1)
        response = self.client.get(reverse("admin:catalogue_product_changelist"))
        self.assertContains(response, '<td class="field-stock">1</td>', html=True)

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

    def test_admin_rejects_second_auction_unit(self):
        for kind in (ListingType.AUCTION, ListingType.AUCTION_BUY_NOW):
            with self.subTest(kind=kind):
                product = self.make_product(listing_type=kind)
                ProductUnit.objects.create(product=product)
                response = self.client.post(
                    reverse("admin:catalogue_productunit_add"),
                    {"product": product.pk, "_save": "Save"},
                )
                self.assertContains(response, "An auction can have at most one unit.")
                self.assertEqual(product.units.count(), 1)
