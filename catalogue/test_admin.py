from base64 import b64decode
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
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
        cls.owner = User.objects.create_user(
            email="music@example.com", first_name="Alex", last_name="Shah"
        )
        cls.category = Category.objects.get(name=CategoryName.STRING)

    def setUp(self):
        self.client.force_login(self.manager)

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
        self.client.force_login(self.owner)
        for model in ("category", "product", "productunit"):
            url = reverse(f"admin:catalogue_{model}_changelist")
            self.assertRedirects(self.client.get(url), f"{reverse('admin:login')}?next={url}")

    def test_create_listing_and_update_inventory(self):
        # A one-pixel GIF exercises the real image field without leaving uploads behind.
        image = SimpleUploadedFile(
            "guitar.gif",
            b64decode("R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw=="),
            content_type="image/gif",
        )
        products_url = reverse("admin:catalogue_product_changelist")
        self.assertIsNone(self.owner.username)
        self.assertContains(self.client.get(reverse("admin:catalogue_product_add")), self.owner.email)
        with TemporaryDirectory() as media, self.settings(MEDIA_ROOT=media):
            response = self.client.post(
                reverse("admin:catalogue_product_add"),
                {
                    "name": "Acoustic guitar",
                    "seller": self.owner.pk,
                    "category": self.category.pk,
                    "description": "Six strings",
                    "specifications": '{"strings": 6}',
                    "price": "8500.00",
                    "listing_type": ListingType.FIXED_PRICE,
                    "image": image,
                    "_save": "Save",
                },
            )
            self.assertRedirects(response, products_url)
            product = Product.objects.get(seller=self.owner)
            self.assertEqual(product.category, self.category)
            self.assertEqual(product.specifications, {"strings": 6})
            self.assertEqual(product.image.url, "/media/products/guitar.gif")
            self.assertTrue(product.image.storage.exists(product.image.name))
        add_url = reverse("admin:catalogue_productunit_add")
        units_url = reverse("admin:catalogue_productunit_changelist")
        self.assertContains(self.client.get(add_url), f"#{product.pk}, {self.owner.email}")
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
        response = self.client.get(products_url, {"q": self.owner.email})
        self.assertContains(response, '<td class="field-stock">1</td>', html=True)

    def test_search_products_and_units_by_owner_email(self):
        for owner in (self.manager, self.owner):
            product = Product.objects.create(
                seller=owner, category=self.category, name="Guitar", description="Demo",
                price="500.00", image="products/guitar.jpg",
            )
            ProductUnit.objects.create(product=product)
        for model in ("product", "productunit"):
            with self.subTest(model=model):
                url = reverse(f"admin:catalogue_{model}_changelist")
                response = self.client.get(url, {"q": self.owner.email.upper()})
                self.assertEqual(response.context["cl"].result_count, 1)
                self.assertContains(response, self.owner.email)
                self.assertNotContains(response, self.manager.email)

    def test_admin_rejects_second_auction_unit(self):
        product = Product.objects.create(
            seller=self.owner, category=self.category, name="Violin", description="Demo",
            price="500.00", listing_type=ListingType.AUCTION, image="products/violin.jpg",
        )
        ProductUnit.objects.create(product=product)
        response = self.client.post(
            reverse("admin:catalogue_productunit_add"), {"product": product.pk, "_save": "Save"}
        )
        self.assertContains(response, "An auction can have at most one unit.")
        self.assertEqual(product.units.count(), 1)
