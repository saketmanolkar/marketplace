from django.contrib import admin
from django.contrib.auth import authenticate, get_user_model
from django.core.exceptions import FieldDoesNotExist, ValidationError
from django.db import IntegrityError, transaction
from django.test import RequestFactory, TestCase

from .models import User


class UserTests(TestCase):
    details = {
        "email": "Alex@Example.COM",
        "first_name": "Alex",
        "last_name": "Shah",
    }

    def test_email_login_and_buyer_defaults(self):
        self.assertIs(get_user_model(), User)
        with self.assertRaises(FieldDoesNotExist):
            User._meta.get_field("username")
        user = User.objects.create_user(**self.details, password="a-test-password")
        self.assertEqual(user.email, "alex@example.com")
        self.assertEqual(user.role, User.Role.BUYER)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertNotEqual(user.password, "a-test-password")
        self.assertEqual(
            authenticate(email="ALEX@example.com", password="a-test-password"), user
        )

    def test_required_fields(self):
        for field in self.details:
            with self.subTest(field=field), self.assertRaises(ValueError):
                User.objects.create_user(**{**self.details, field: "  "})
        with self.assertRaises(ValidationError):
            User.objects.create_user(**{**self.details, "email": "invalid"})

    def test_save_normalizes_email_and_database_prevents_case_duplicates(self):
        user = User.objects.create_user(**self.details)
        user.email = "  Updated@Example.COM "
        user.save()
        user.refresh_from_db()
        self.assertEqual(user.email, "updated@example.com")
        # bulk_create bypasses save(), exercising the database constraint.
        duplicate = User(**{**self.details, "email": "UPDATED@example.com"})
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.bulk_create([duplicate])

    def test_superuser_defaults_and_permissions(self):
        user = User.objects.create_superuser(**self.details)
        self.assertEqual(user.role, User.Role.SELLER)
        self.assertTrue(user.is_staff)
        self.assertTrue(user.is_superuser)
        self.assertTrue(user.has_perm("users.change_user"))
        for flag in ("is_staff", "is_superuser"):
            with self.subTest(flag=flag), self.assertRaises(ValueError):
                User.objects.create_superuser(**self.details, **{flag: False})

    def test_admin_can_add_and_edit_a_seller_without_granting_staff_access(self):
        request = RequestFactory().get("/")
        request.user = User(is_staff=True, is_superuser=True)
        user_admin = admin.site.get_model_admin(User)
        add_form = user_admin.get_form(request)
        form = add_form(
            data={
                **self.details,
                "role": User.Role.SELLER,
                "usable_password": "true",
                "password1": "Example-pass-529!",
                "password2": "Example-pass-529!",
            }
        )
        self.assertTrue(form.is_valid(), form.errors)
        user = form.save()
        self.assertTrue(user.check_password("Example-pass-529!"))
        self.assertEqual(user.role, User.Role.SELLER)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        change_form = user_admin.get_form(request, user)(instance=user)
        self.assertNotIn("username", change_form.fields)
        for field in ("email", "first_name", "last_name", "role"):
            self.assertTrue(change_form.fields[field].required)
