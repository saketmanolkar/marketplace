# Capture createsuperuser output and temporarily supply its password through the environment.
from io import StringIO
from unittest.mock import patch

# Check admin registration and both the synchronous and asynchronous login paths.
from django.contrib import admin
from django.contrib.auth import aauthenticate, authenticate, get_user_model
# Check missing legacy fields and run the same account command used by manage.py.
from django.core.exceptions import FieldDoesNotExist, ValidationError
from django.core.management import call_command
# Isolate duplicate inserts and use RequestFactory to build requests for admin forms.
from django.db import IntegrityError, transaction
from django.test import RequestFactory, TestCase

# Compare the project's User class with the model Django resolves from settings.
from .models import User


class UserTests(TestCase):
    # Shared identity values. The mixed-case email checks normalization.
    details = {
        "email": "Alex@Example.COM",
        "first_name": "Alex",
        "last_name": "Shah",
    }

    def test_user_has_no_marketplace_role_field(self):
        with self.assertRaises(FieldDoesNotExist):
            User._meta.get_field("role")

    # Marketplace accounts start active without administrative privileges.
    def test_email_login_and_regular_user_defaults(self):
        self.assertIs(get_user_model(), User)
        user = User.objects.create_user(**self.details, password="a-test-password")
        self.assertIsNone(user.username)
        self.assertEqual(user.get_username(), "alex@example.com")
        self.assertEqual(user.email, "alex@example.com")
        self.assertTrue(user.is_active)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertNotEqual(user.password, "a-test-password")
        self.assertTrue(user.check_password("a-test-password"))
        self.assertEqual(
            authenticate(email="alex@example.com", password="a-test-password"), user
        )
        self.assertEqual(
            authenticate(email="  ALEX@Example.COM  ", password="a-test-password"), user
        )

    def test_optional_display_name_cannot_be_used_to_log_in(self):
        user = User.objects.create_user(**self.details, username="alex", password="a-test-password")
        self.assertIsNone(authenticate(username=user.username, password="a-test-password"))
        self.assertEqual(authenticate(email=user.email, password="a-test-password"), user)

    def test_wrong_password_and_inactive_account_are_rejected(self):
        user = User.objects.create_user(**self.details, password="a-test-password")
        self.assertIsNone(authenticate(email=user.email, password="wrong"))
        user.is_active = False
        user.save(update_fields=["is_active"])
        self.assertIsNone(authenticate(email=user.email, password="a-test-password"))

    def test_multiple_missing_and_blank_usernames_are_stored_as_null(self):
        for index, optional in enumerate(({}, {}, {"username": ""}, {"username": "  "})):
            User.objects.create_user(
                f"music{index}@example.com", first_name="Alex", last_name="Shah", **optional
            )
        self.assertEqual(User.objects.filter(username__isnull=True).count(), 4)

    async def test_async_creation_and_email_authentication(self):
        user = await User.objects.acreate_user(**self.details, password="a-test-password")
        self.assertIsNone(user.username)
        self.assertEqual(
            await aauthenticate(email="ALEX@example.com", password="a-test-password"), user
        )
        manager = await User.objects.acreate_superuser(
            "Admin@Example.com", "a-test-password", first_name="Sam", last_name="Shah"
        )
        self.assertTrue(manager.is_staff and manager.is_superuser)
        self.assertIsNone(manager.username)
        self.assertTrue(await manager.acheck_password("a-test-password"))
        for flag in ("is_staff", "is_superuser"):
            with self.subTest(flag=flag), self.assertRaises(ValueError):
                await User.objects.acreate_superuser(**self.details, **{flag: False})

    # Two accounts cannot share a username, even with different emails.
    def test_duplicate_username_with_different_email(self):
        User.objects.create_user(**self.details, username="alex")
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create_user(
                **{**self.details, "username": "alex", "email": "other@example.com"}
            )

    # Email uniqueness ignores letter case, so a second username cannot reuse it.
    def test_duplicate_email_with_different_username(self):
        User.objects.create_user(**self.details)
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create_user(
                **{**self.details, "username": "other", "email": "ALEX@example.com"}
            )

    def test_required_fields(self):
        self.assertEqual(User.USERNAME_FIELD, "email")
        self.assertEqual(User.REQUIRED_FIELDS, ["first_name", "last_name"])
        for field in self.details:
            with self.subTest(field=field), self.assertRaises(ValueError):
                User.objects.create_user(**{**self.details, field: "  "})
        for field in User.REQUIRED_FIELDS:
            with self.subTest(missing=field), self.assertRaises(ValueError):
                User.objects.create_user(**{k: v for k, v in self.details.items() if k != field})

    def test_database_rejects_empty_identity_fields_when_validation_is_skipped(self):
        for field in self.details:
            user = User(**{**self.details, field: ""})
            with self.subTest(field=field), self.assertRaises(IntegrityError), transaction.atomic():
                User.objects.bulk_create([user])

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

    # Django's own flags control staff access and superuser permissions.
    def test_superuser_defaults_and_permissions(self):
        user = User.objects.create_superuser(**self.details, password="a-test-password")
        self.assertIsNone(user.username)
        self.assertEqual(user.email, "alex@example.com")
        self.assertTrue(user.check_password("a-test-password"))
        self.assertTrue(user.is_active)
        self.assertTrue(user.is_staff)
        self.assertTrue(user.is_superuser)
        self.assertTrue(user.has_perm("users.change_user"))
        for flag in ("is_staff", "is_superuser"):
            with self.subTest(flag=flag), self.assertRaises(ValueError):
                User.objects.create_superuser(**self.details, **{flag: False})

    def test_createsuperuser_command_requires_no_username(self):
        with patch.dict("os.environ", {"DJANGO_SUPERUSER_PASSWORD": "a-test-password"}):
            call_command("createsuperuser", interactive=False, stdout=StringIO(), **self.details)
        user = User.objects.get(email="alex@example.com")
        self.assertIsNone(user.username)
        self.assertTrue(user.is_superuser and user.is_staff)
        self.assertTrue(user.check_password("a-test-password"))

    def test_admin_user_forms_and_default_permissions(self):
        request = RequestFactory().get("/")
        request.user = User(is_staff=True, is_superuser=True)
        user_admin = admin.site.get_model_admin(User)
        self.assertEqual(user_admin.list_display[0], "email")
        self.assertEqual(user_admin.ordering, ("email",))
        self.assertCountEqual(user_admin.search_fields, (*self.details, "username"))
        add_form = user_admin.get_form(request)
        form = add_form(
            data={
                **self.details,
                "usable_password": "true",
                "password1": "Example-pass-529!",
                "password2": "Example-pass-529!",
            }
        )
        self.assertTrue(form.is_valid(), form.errors)
        user = form.save()
        self.assertIsNone(user.username)
        self.assertTrue(user.check_password("Example-pass-529!"))
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        change_form = user_admin.get_form(request, user)(instance=user)
        for field in self.details:
            self.assertTrue(form.fields[field].required)
            self.assertTrue(change_form.fields[field].required)
        self.assertFalse(form.fields["username"].required)
        self.assertFalse(change_form.fields["username"].required)
        for field in ("is_staff", "is_superuser", "is_active", "groups", "user_permissions"):
            self.assertIn(field, change_form.fields)
