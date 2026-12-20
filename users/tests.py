from django.contrib import admin
from django.contrib.auth import authenticate, get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import RequestFactory, TestCase

from .models import User


class UserTests(TestCase):
    # Shared identity values. The mixed-case email checks normalization.
    details = {
        "username": "alex",
        "email": "Alex@Example.COM",
        "first_name": "Alex",
        "last_name": "Shah",
    }

    # A normal account logs in with username, stores a lowercase email, and stays a buyer.
    def test_username_login_and_buyer_defaults(self):
        self.assertIs(get_user_model(), User)
        user = User.objects.create_user(**self.details, password="a-test-password")
        self.assertEqual(user.get_username(), "alex")
        self.assertEqual(user.email, "alex@example.com")
        self.assertEqual(user.role, User.Role.BUYER)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertNotEqual(user.password, "a-test-password")
        self.assertEqual(
            authenticate(username="alex", password="a-test-password"), user
        )

    # Email is stored on the account, but it is not accepted as a login name.
    def test_email_is_not_a_login_identifier(self):
        user = User.objects.create_user(**self.details, password="a-test-password")
        self.assertIsNone(authenticate(email=user.email, password="a-test-password"))
        self.assertIsNone(authenticate(username=user.email, password="a-test-password"))

    # Two accounts cannot share a username, even with different emails.
    def test_duplicate_username_with_different_email(self):
        User.objects.create_user(**self.details)
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create_user(**{**self.details, "email": "other@example.com"})

    # Email uniqueness ignores letter case, so a second username cannot reuse it.
    def test_duplicate_email_with_different_username(self):
        User.objects.create_user(**self.details)
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create_user(
                **{**self.details, "username": "other", "email": "ALEX@example.com"}
            )

    # Username is the login field. Blank username, email, first name, or last name is rejected.
    def test_required_fields(self):
        self.assertEqual(User.USERNAME_FIELD, "username")
        self.assertCountEqual(User.REQUIRED_FIELDS, ["email", "first_name", "last_name"])
        for field in self.details:
            with self.subTest(field=field), self.assertRaises(ValueError):
                User.objects.create_user(**{**self.details, field: "  "})

    # Usernames cannot contain spaces, and emails must be real addresses.
    def test_invalid_username_and_email(self):
        for field, value in (("username", "invalid name"), ("email", "invalid")):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                User.objects.create_user(**{**self.details, field: value})

    # save() lowercases the email, and the database still blocks a case-variant duplicate.
    def test_save_normalizes_email_and_database_prevents_case_duplicates(self):
        user = User.objects.create_user(**self.details)
        user.email = "  Updated@Example.COM "
        user.save()
        user.refresh_from_db()
        self.assertEqual(user.email, "updated@example.com")
        # bulk_create bypasses save(), exercising the database constraint.
        duplicate = User(
            **{**self.details, "username": "other", "email": "UPDATED@example.com"}
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.bulk_create([duplicate])

    # A superuser is staff, can change users, and defaults to the seller role.
    def test_superuser_defaults_and_permissions(self):
        user = User.objects.create_superuser(**self.details, password="a-test-password")
        self.assertEqual(user.username, "alex")
        self.assertEqual(user.email, "alex@example.com")
        self.assertTrue(user.check_password("a-test-password"))
        self.assertEqual(user.role, User.Role.SELLER)
        self.assertTrue(user.is_staff)
        self.assertTrue(user.is_superuser)
        self.assertTrue(user.has_perm("users.change_user"))
        for flag in ("is_staff", "is_superuser"):
            with self.subTest(flag=flag), self.assertRaises(ValueError):
                User.objects.create_superuser(**self.details, **{flag: False})

    # Admin can create and edit a seller without making that account staff.
    def test_admin_can_add_and_edit_a_seller_without_granting_staff_access(self):
        request = RequestFactory().get("/")
        request.user = User(is_staff=True, is_superuser=True)
        user_admin = admin.site.get_model_admin(User)
        self.assertIn("username", user_admin.list_display)
        self.assertCountEqual(user_admin.search_fields, self.details)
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
        self.assertEqual(user.username, "alex")
        self.assertTrue(user.check_password("Example-pass-529!"))
        self.assertEqual(user.role, User.Role.SELLER)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        change_form = user_admin.get_form(request, user)(instance=user)
        for field in (*self.details, "role"):
            self.assertTrue(form.fields[field].required)
            self.assertTrue(change_form.fields[field].required)
