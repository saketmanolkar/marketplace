# Resolve admin routes and test them with staff who have different view permissions.
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.urls import reverse

# Reuse the model tests' store data to verify read-only cart and order screens.
from .models import Cart, CartItem, Order, OrderItem, OrderStatus, PaymentStatus, PurchaseType
from .tests import StoreData


class OrdersAdminTests(StoreData):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.cart = Cart.objects.create(user=cls.customer)
        cls.line = CartItem.objects.create(cart=cls.cart, product=cls.guitar, quantity=2)
        cls.order = Order.objects.create(user=cls.customer, total_amount=500)
        cls.item = OrderItem.objects.create(
            order=cls.order,
            product_unit=cls.first,
            purchase_price=500,
            purchase_type=PurchaseType.FIXED_PRICE,
        )
        cls.records = (cls.cart, cls.line, cls.order, cls.item)
        cls.manager = get_user_model().objects.create_superuser(
            email="manager@example.com", first_name="Kim", last_name="Lee"
        )
        cls.staff = get_user_model().objects.create_user(
            email="staff@example.com", first_name="Alex", last_name="Lin", is_staff=True
        )

    def url(self, obj, action="changelist"):
        args = [obj.pk] if action in ("change", "delete") else []
        return reverse(f"admin:orders_{obj._meta.model_name}_{action}", args=args)

    def test_registered_and_view_permissions_required(self):
        for obj in self.records:
            self.assertTrue(admin.site.is_registered(type(obj)))
            url = self.url(obj)
            self.client.force_login(self.customer)
            self.assertRedirects(self.client.get(url), f"{reverse('admin:login')}?next={url}")
            self.client.force_login(self.staff)
            self.assertEqual(self.client.get(url).status_code, 403)
            self.assertEqual(self.client.get(self.url(obj, "change")).status_code, 403)

    def test_staff_can_inspect_only_permitted_records_and_inlines(self):
        self.client.force_login(self.staff)
        permissions = Permission.objects.filter(content_type__app_label="orders")
        for obj, child in ((self.cart, self.line), (self.order, self.item)):
            self.staff.user_permissions.add(
                permissions.get(codename=f"view_{obj._meta.model_name}")
            )
            page = self.client.get(self.url(obj, "change"))
            self.assertContains(page, self.customer.email)
            self.assertNotContains(page, "Guitar")
            self.staff.user_permissions.add(
                permissions.get(codename=f"view_{child._meta.model_name}")
            )
            page = self.client.get(self.url(obj, "change"))
            self.assertContains(page, "Guitar")
            self.assertNotContains(page, 'name="_save"')
            self.assertNotContains(page, 'name="items-0-product_unit"')

    def test_admin_search_filters_and_details(self):
        self.client.force_login(self.manager)
        for obj in self.records:
            self.assertEqual(self.client.get(self.url(obj, "change")).status_code, 200)
            self.assertNotContains(self.client.get(self.url(obj)), "delete_selected")
        for obj, query in (
            (self.cart, "Sam"),
            (self.line, "Guitar"),
            (self.order, self.customer.email),
            (self.order, str(self.order.pk)),
            (self.item, "Guitar"),
        ):
            with self.subTest(query=query):
                page = self.client.get(self.url(obj), {"q": query})
                self.assertEqual(list(page.context["cl"].result_list), [obj])
        for obj, filters in (
            (self.order, {"status__exact": "CONFIRMED"}),
            (self.order, {"payment_status__exact": "FAILED"}),
            (self.item, {"purchase_type__exact": "BUY_NOW"}),
            (self.line, {"product__listing_type__exact": "AUCTION_BUY_NOW"}),
        ):
            page = self.client.get(self.url(obj), filters)
            self.assertEqual(list(page.context["cl"].result_list), [])

    def test_superuser_cannot_manipulate_payments_prices_or_inventory(self):
        self.client.force_login(self.manager)
        data = {
            "status": "CONFIRMED",
            "payment_status": "PAID",
            "total_amount": "1.00",
            "purchase_price": "1.00",
            "product_unit": self.second.pk,
            "items-0-product_unit": self.second.pk,
            "items-0-purchase_price": "1.00",
            "post": "yes",
            "_save": "Save",
        }
        for obj in self.records:
            for action in ("add", "change", "delete"):
                with self.subTest(model=obj._meta.model_name, action=action):
                    self.assertEqual(self.client.post(self.url(obj, action), data).status_code, 403)
        self.order.refresh_from_db()
        self.item.refresh_from_db()
        self.assertEqual(self.order.status, OrderStatus.PENDING)
        self.assertEqual(self.order.payment_status, PaymentStatus.PENDING)
        self.assertIsNone(self.order.paid_at)
        self.assertEqual(self.order.total_amount, 500)
        self.assertEqual(self.item.purchase_price, 500)
        self.assertEqual(self.item.product_unit, self.first)
        self.assertEqual(self.guitar.available_units, 2)
