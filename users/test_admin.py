# Generate a fresh password for each test account workflow.
from secrets import token_urlsafe

# Use the test client, named admin routes and local form times to reproduce browser submissions.
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

# Reload accounts from the database to check the changes made through the admin.
from .models import User


class AdminWorkflowTests(TestCase):
    # All accounts live in Django's temporary test database.
    def setUp(self):
        self.password = token_urlsafe(24)

    def login_to_admin(self, identifier):
        # Django's login form still posts the email under the key "username".
        return self.client.post(
            reverse("admin:login"),
            {"username": identifier, "password": self.password, "next": reverse("admin:index")},
        )

    def create_manager(self):
        return User.objects.create_superuser(
            email="manager@example.com",
            first_name="Sam",
            last_name="Shah",
            password=self.password,
        )

    def edit_user(self, user, **changes):
        # The admin form submits dates and times separately and omits unchecked boxes.
        joined = timezone.localtime(user.date_joined)
        data = {
            "username": user.username or "",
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

    def test_login_label_and_rejection_of_display_name(self):
        manager = self.create_manager()
        manager.username = "display_name"
        manager.save()
        page = self.client.get(reverse("admin:login"))
        self.assertEqual(page.context["form"].fields["username"].label, "Email address")
        self.assertContains(page, "Email address:")
        response = self.login_to_admin(manager.username)
        self.assertTrue(response.context["form"].non_field_errors())
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertRedirects(self.login_to_admin(manager.email), reverse("admin:index"))

    def test_superuser_can_log_in_create_and_edit_a_user(self):
        manager = self.create_manager()
        self.assertRedirects(self.login_to_admin(manager.email.upper()), reverse("admin:index"))

        response = self.client.post(
            reverse("admin:users_user_add"),
            {
                "email": "  Taylor@Example.com  ",
                "first_name": "Taylor",
                "last_name": "Shah",
                "usable_password": "true",
                "password1": self.password,
                "password2": self.password,
                "_save": "Save",
            },
        )
        self.assertEqual(response.status_code, 302)
        user = User.objects.get(email="taylor@example.com")
        self.assertIsNone(user.username)
        self.assertTrue(user.is_active)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertTrue(user.check_password(self.password))

        self.edit_user(user, first_name="Robin", username="robin", is_active="on")
        self.assertEqual(user.first_name, "Robin")
        self.assertEqual(user.username, "robin")
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.edit_user(user, username="", is_active="on")
        self.assertIsNone(user.username)

    def test_admin_search_and_password_change(self):
        self.client.force_login(self.create_manager())
        user = User.objects.create_user(
            email="music@example.com", first_name="Taylor", last_name="Lee",
            username="guitarist", password=self.password,
        )
        for query in ("MUSIC@example.com", "Taylor", "Lee", "guitarist"):
            with self.subTest(query=query):
                response = self.client.get(reverse("admin:users_user_changelist"), {"q": query})
                self.assertEqual(list(response.context["cl"].result_list), [user])

        new_password = token_urlsafe(24)
        response = self.client.post(
            reverse("admin:auth_user_password_change", args=[user.pk]),
            {"usable_password": "true", "password1": new_password, "password2": new_password},
        )
        self.assertRedirects(response, reverse("admin:users_user_change", args=[user.pk]))
        user.refresh_from_db()
        self.assertTrue(user.check_password(new_password))
        self.assertFalse(user.check_password(self.password))

    def test_superuser_can_manage_account_status_and_privileges(self):
        self.client.force_login(self.create_manager())
        user = User.objects.create_user(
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
            email="taylor@example.com",
            first_name="Taylor",
            last_name="Shah",
            password=self.password,
        )
        response = self.login_to_admin(user.email)
        self.assertTrue(response.context["form"].non_field_errors())
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(self.client.get(reverse("admin:index")).status_code, 302)

    def test_staff_without_user_permissions_cannot_manage_users(self):
        staff = User.objects.create_user(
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
