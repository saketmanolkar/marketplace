from secrets import token_urlsafe

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import User


class AdminWorkflowTests(TestCase):
    # All accounts live in Django's temporary test database.
    def setUp(self):
        self.password = token_urlsafe(24)

    def login_to_admin(self, username):
        return self.client.post(
            reverse("admin:login"),
            {"username": username, "password": self.password, "next": reverse("admin:index")},
        )

    def create_manager(self):
        return User.objects.create_superuser(
            username="manager",
            email="manager@example.com",
            first_name="Sam",
            last_name="Shah",
            password=self.password,
        )

    def edit_user(self, user, **changes):
        # The admin form submits dates and times separately and omits unchecked boxes.
        joined = timezone.localtime(user.date_joined)
        data = {
            "username": user.username,
            "email": user.email,
            "first_name": user.first_name,
            "last_name": user.last_name,
            "date_joined_0": joined.strftime("%Y-%m-%d"),
            "date_joined_1": joined.strftime("%H:%M:%S"),
            "_save": "Save",
            **changes,
        }
        url = reverse("admin:users_user_change", args=[user.pk])
        self.assertRedirects(self.client.post(url, data), reverse("admin:users_user_changelist"))
        user.refresh_from_db()

    def test_superuser_can_log_in_create_and_edit_a_user(self):
        manager = self.create_manager()
        self.assertRedirects(self.login_to_admin(manager.username), reverse("admin:index"))

        response = self.client.post(
            reverse("admin:users_user_add"),
            {
                "username": "taylor",
                "email": "taylor@example.com",
                "first_name": "Taylor",
                "last_name": "Shah",
                "usable_password": "true",
                "password1": self.password,
                "password2": self.password,
                "_save": "Save",
            },
        )
        self.assertEqual(response.status_code, 302)
        user = User.objects.get(username="taylor")
        self.assertTrue(user.is_active)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertTrue(user.check_password(self.password))

        self.edit_user(user, first_name="Robin", is_active="on")
        self.assertEqual(user.first_name, "Robin")
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)

    def test_superuser_can_manage_account_status_and_privileges(self):
        self.client.force_login(self.create_manager())
        user = User.objects.create_user(
            username="taylor",
            email="taylor@example.com",
            first_name="Taylor",
            last_name="Shah",
        )
        flags = ("is_active", "is_staff", "is_superuser")
        for enabled in (flags, (), ("is_active",)):
            with self.subTest(enabled=enabled):
                self.edit_user(user, **dict.fromkeys(enabled, "on"))
                for flag in flags:
                    self.assertEqual(getattr(user, flag), flag in enabled)

    def test_regular_user_cannot_log_in_to_admin(self):
        user = User.objects.create_user(
            username="taylor",
            email="taylor@example.com",
            first_name="Taylor",
            last_name="Shah",
            password=self.password,
        )
        response = self.login_to_admin(user.username)
        self.assertTrue(response.context["form"].non_field_errors())
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(self.client.get(reverse("admin:index")).status_code, 302)

    def test_staff_without_user_permissions_cannot_manage_users(self):
        staff = User.objects.create_user(
            username="assistant",
            email="assistant@example.com",
            first_name="Lee",
            last_name="Shah",
            is_staff=True,
        )
        self.client.force_login(staff)
        self.assertEqual(self.client.get(reverse("admin:index")).status_code, 200)
        for url in (
            reverse("admin:users_user_changelist"),
            reverse("admin:users_user_add"),
            reverse("admin:users_user_change", args=[staff.pk]),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)
