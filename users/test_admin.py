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

    def test_superuser_can_log_in_create_both_roles_and_edit_a_user(self):
        User.objects.create_superuser(
            username="manager",
            email="manager@example.com",
            first_name="Sam",
            last_name="Shah",
            password=self.password,
        )
        self.assertRedirects(self.login_to_admin("manager"), reverse("admin:index"))

        for role in (User.Role.BUYER, User.Role.SELLER):
            with self.subTest(role=role):
                username = role.lower()
                response = self.client.post(
                    reverse("admin:users_user_add"),
                    {
                        "username": username,
                        "email": f"{username}@example.com",
                        "first_name": "Taylor",
                        "last_name": "Shah",
                        "role": role,
                        "usable_password": "true",
                        "password1": self.password,
                        "password2": self.password,
                        "_save": "Save",
                    },
                )
                self.assertEqual(response.status_code, 302)
                user = User.objects.get(username=username)
                self.assertEqual(user.role, role)
                self.assertFalse(user.is_staff)
                self.assertFalse(user.is_superuser)
                self.assertTrue(user.check_password(self.password))

        seller = User.objects.get(username="seller")
        # The admin form submits the date and time as separate fields.
        joined = timezone.localtime(seller.date_joined)
        response = self.client.post(
            reverse("admin:users_user_change", args=[seller.pk]),
            {
                "username": seller.username,
                "email": seller.email,
                "first_name": "Robin",
                "last_name": seller.last_name,
                "role": seller.role,
                "is_active": "on",
                "date_joined_0": joined.strftime("%Y-%m-%d"),
                "date_joined_1": joined.strftime("%H:%M:%S"),
                "_save": "Save",
            },
        )
        self.assertRedirects(response, reverse("admin:users_user_changelist"))
        seller.refresh_from_db()
        self.assertEqual(seller.first_name, "Robin")
        self.assertEqual(seller.role, User.Role.SELLER)
        self.assertFalse(seller.is_staff)

    def test_marketplace_roles_do_not_grant_admin_access(self):
        for role in (User.Role.BUYER, User.Role.SELLER):
            with self.subTest(role=role):
                user = User.objects.create_user(
                    username=role.lower(),
                    email=f"{role.lower()}@example.com",
                    first_name="Taylor",
                    last_name="Shah",
                    role=role,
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
