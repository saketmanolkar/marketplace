"""Exercise real Django sessions, CSRF middleware and PostgreSQL uniqueness checks."""

import json
from concurrent.futures import ThreadPoolExecutor
from http.cookiejar import CookieJar
from secrets import token_urlsafe
from threading import Barrier
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener

from django.conf import settings
from django.contrib.sessions.models import Session
from django.db import connection, connections
from django.test import LiveServerTestCase, TestCase, TransactionTestCase
from rest_framework.test import APIClient

from .models import User

CSRF = "/api/auth/csrf/"
REGISTER = "/api/auth/register/"
LOGIN = "/api/auth/login/"
LOGOUT = "/api/auth/logout/"
ME = "/api/auth/me/"


def registration_data(**changes):
    """Create a valid public request with a fresh password for each test."""
    password = token_urlsafe(24)
    return {
        "email": "alex@example.com",
        "first_name": "Alex",
        "last_name": "Shah",
        "username": "alex",
        "password": password,
        "confirm_password": password,
        **changes,
    }


def csrf_token(client):
    """Let the client store the cookie and use the masked value from the JSON body."""
    return client.get(CSRF).json()["csrf_token"]


def post(client, url, data, token):
    """Send the same cookie and header combination as a same-origin React client."""
    return client.post(url, data, format="json", HTTP_X_CSRFTOKEN=token)


class RegistrationTests(TestCase):
    """Verify input validation, password security and customer-only registration."""

    def setUp(self):
        self.client = APIClient(enforce_csrf_checks=True)
        self.token = csrf_token(self.client)
        self.data = registration_data()

    def register(self, **changes):
        return post(self.client, REGISTER, {**self.data, **changes}, self.token)

    def test_created_customer_has_hashed_password_and_no_login_or_privileges(self):
        response = self.register(email="  ALEX@EXAMPLE.COM  ")
        self.assertEqual(response.status_code, 201)
        user = User.objects.get()
        self.assertEqual(response.json(), {
            "id": user.pk, "email": "alex@example.com", "username": "alex", "role": "buyer"
        })
        self.assertEqual((user.first_name, user.last_name), ("Alex", "Shah"))
        self.assertTrue(user.check_password(self.data["password"]))
        self.assertNotEqual(user.password, self.data["password"])
        self.assertTrue(user.is_active)
        self.assertFalse(user.is_staff or user.is_superuser)
        self.assertFalse(user.groups.exists() or user.user_permissions.exists())
        self.assertNotIn(settings.SESSION_COOKIE_NAME, response.cookies)
        self.assertEqual(self.client.get(ME).status_code, 403)

    def test_optional_missing_blank_and_null_username(self):
        self.data.pop("username")
        for index, extra in enumerate(({}, {"username": " "}, {"username": None})):
            response = self.register(email=f"music{index}@example.com", **extra)
            self.assertEqual(response.status_code, 201)
            self.assertIsNone(response.json()["username"])
        self.assertEqual(User.objects.filter(username__isnull=True).count(), 3)

    def test_required_fields(self):
        for field in ("email", "first_name", "last_name", "password", "confirm_password"):
            with self.subTest(field=field):
                data = self.data.copy()
                data.pop(field)
                response = post(self.client, REGISTER, data, self.token)
                self.assertEqual(response.status_code, 400)
                self.assertIn(field, response.json())
        self.assertFalse(User.objects.exists())

    def test_invalid_identity_and_password_mismatch(self):
        for field, value in (("email", "invalid"), ("username", "bad name"),
                             ("first_name", " "), ("last_name", ""), ("confirm_password", "wrong")):
            with self.subTest(field=field):
                response = self.register(**{field: value})
                self.assertEqual(response.status_code, 400)
                self.assertIn(field, response.json())
                self.assertNotIn(self.data["password"], response.content.decode())
        self.assertFalse(User.objects.exists())

    def test_weak_common_numeric_and_similar_passwords(self):
        for password in ("aB-1", "password", "537270195550", "alex@example.com"):
            with self.subTest(password_type=len(password)):
                response = self.register(password=password, confirm_password=password)
                self.assertEqual(response.status_code, 400)
                self.assertIn("password", response.json())
        self.assertFalse(User.objects.exists())

    def test_passwords_must_be_json_strings(self):
        response = self.register(password=12345678.25, confirm_password=12345678.25)
        self.assertEqual(response.status_code, 400)
        self.assertIn("password", response.json())
        self.assertIn("confirm_password", response.json())
        self.assertFalse(User.objects.exists())

    def test_exact_and_case_variant_duplicate_email(self):
        self.assertEqual(self.register().status_code, 201)
        for email in ("alex@example.com", " Alex@EXAMPLE.com "):
            response = self.register(email=email, username="other")
            self.assertEqual(response.status_code, 400)
            self.assertIn("email", response.json())
        self.assertEqual(User.objects.count(), 1)

    def test_duplicate_username_including_unicode_normalization(self):
        self.assertEqual(self.register().status_code, 201)
        for username in ("alex", "ａｌｅｘ"):
            response = self.register(email="other@example.com", username=username)
            self.assertEqual(response.status_code, 400)
            self.assertIn("username", response.json())
        self.assertEqual(User.objects.count(), 1)

    def test_reject_privilege_fields_even_with_otherwise_valid_input(self):
        for field, value in (
            ("is_staff", True), ("is_superuser", True), ("is_active", False),
            ("groups", [1]), ("user_permissions", [1]), ("role", "admin"), ("id", 5),
        ):
            with self.subTest(field=field):
                response = self.register(**{field: value})
                self.assertEqual(response.status_code, 400)
        self.assertFalse(User.objects.exists())

    def test_missing_or_invalid_registration_csrf(self):
        for client, header in (
            (APIClient(enforce_csrf_checks=True), self.token),
            (self.client, ""), (self.client, "invalid"),
        ):
            response = post(client, REGISTER, self.data, header)
            self.assertEqual(response.status_code, 403)
            self.assertIn("detail", response.json())
        self.assertEqual(self.client.post(REGISTER, self.data, format="json").status_code, 403)
        self.assertFalse(User.objects.exists())

    def test_untrusted_origin_rejected_even_with_token(self):
        response = self.client.post(
            REGISTER, self.data, format="json", HTTP_X_CSRFTOKEN=self.token,
            HTTP_ORIGIN="https://untrusted.example",
        )
        self.assertEqual(response.status_code, 403)
        self.assertNotIn("Access-Control-Allow-Origin", response)
        self.assertFalse(User.objects.exists())


class SessionTests(TestCase):
    """Sign in via HTTP and verify the identity Django restores on subsequent requests."""

    @classmethod
    def setUpTestData(cls):
        cls.password = " " + token_urlsafe(24) + " "
        cls.buyer = User.objects.create_user(
            "buyer@example.com", cls.password, first_name="Lee", last_name="Shah",
            username="musician",
        )
        cls.manager = User.objects.create_superuser(
            "manager@example.com", cls.password, first_name="Kim", last_name="Lee",
        )
        cls.staff = User.objects.create_user(
            "assistant@example.com", cls.password, first_name="Sam", last_name="Lee", is_staff=True,
        )

    def setUp(self):
        self.client = APIClient(enforce_csrf_checks=True)
        self.token = csrf_token(self.client)
        self.credentials = {"email": self.buyer.email, "password": self.password}

    def login(self, **changes):
        return post(self.client, LOGIN, {**self.credentials, **changes}, self.token)

    def test_csrf_endpoint_masked_token_cookie_and_no_session_id(self):
        response = self.client.get(CSRF)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json()), {"csrf_token"})
        cookie = response.cookies[settings.CSRF_COOKIE_NAME]
        self.assertNotEqual(cookie.value, response.json()["csrf_token"])
        self.assertEqual(cookie["samesite"], "Lax")
        self.assertNotIn(settings.SESSION_COOKIE_NAME, response.cookies)
        self.assertIn("no-store", response["Cache-Control"])
        login = post(self.client, LOGIN, self.credentials, response.json()["csrf_token"])
        self.assertEqual(login.status_code, 200)

    def test_email_login_persists_and_exposes_only_safe_fields(self):
        response = self.login(email="  BUYER@Example.COM  ")
        self.assertEqual(response.status_code, 200)
        expected = {
            "id": self.buyer.pk, "email": self.buyer.email, "username": "musician", "role": "buyer"
        }
        self.assertEqual(response.json(), expected)
        cookie = response.cookies[settings.SESSION_COOKIE_NAME]
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["samesite"], "Lax")
        self.assertTrue(Session.objects.filter(session_key=cookie.value).exists())
        for _ in range(2):
            me = self.client.get(ME, {"id": self.manager.pk})
            self.assertEqual(me.status_code, 200)
            self.assertEqual(me.json(), expected)
            self.assertIn("no-store", me["Cache-Control"])

    def test_administrator_and_staff_display_role_does_not_change_permissions(self):
        for user in (self.manager, self.staff):
            self.token = csrf_token(self.client)
            response = self.login(email=user.email)
            self.assertEqual(response.status_code, 200)
            expected = {"id": user.pk, "email": user.email, "username": None, "role": "admin"}
            self.assertEqual(response.json(), expected)
            self.assertEqual(self.client.get(ME).json(), expected)
        self.assertFalse(self.staff.has_perm("users.change_user"))

    def test_unknown_wrong_and_inactive_credentials_return_same_error(self):
        wrong = self.login(password=self.password.strip())
        unknown = self.login(email="unknown@example.com")
        self.buyer.is_active = False
        self.buyer.save(update_fields=["is_active"])
        inactive = self.login()
        for response in (wrong, unknown, inactive):
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.json(), {"non_field_errors": ["Invalid email or password."]})
        self.assertEqual(self.client.get(ME).status_code, 403)

    def test_missing_credentials_and_username_only_rejected(self):
        for data in ({}, {"email": self.buyer.email}, {"password": self.password},
                     {"username": self.buyer.username, "password": self.password}):
            self.assertEqual(post(self.client, LOGIN, data, self.token).status_code, 400)
        self.assertFalse(Session.objects.exists())

    def test_unauthenticated_me_and_logout_denied(self):
        self.assertEqual(self.client.get(ME).status_code, 403)
        self.assertEqual(post(self.client, LOGOUT, {}, self.token).status_code, 403)

    def test_anonymous_login_requires_csrf(self):
        self.assertEqual(self.client.post(LOGIN, self.credentials, format="json").status_code, 403)
        self.assertEqual(post(self.client, LOGIN, self.credentials, "invalid").status_code, 403)
        self.assertFalse(Session.objects.exists())

    def test_login_replaces_anonymous_session_key(self):
        # Establish a real anonymous database session before authenticating.
        anonymous = self.client.session
        anonymous["pre_login"] = True
        anonymous.save()
        old_key = anonymous.session_key
        self.assertTrue(Session.objects.filter(session_key=old_key).exists())
        response = self.login()
        self.assertNotEqual(old_key, response.cookies[settings.SESSION_COOKIE_NAME].value)
        self.assertFalse(Session.objects.filter(session_key=old_key).exists())

    def test_login_rotates_csrf_and_logout_requires_updated_token(self):
        before = self.client.cookies[settings.CSRF_COOKIE_NAME].value
        self.login()
        self.assertNotEqual(self.client.cookies[settings.CSRF_COOKIE_NAME].value, before)
        self.assertEqual(self.client.post(LOGOUT, {}, format="json").status_code, 403)
        self.assertEqual(post(self.client, LOGOUT, {}, self.token).status_code, 403)
        self.assertEqual(self.client.get(ME).status_code, 200)
        self.assertEqual(post(self.client, LOGOUT, {}, csrf_token(self.client)).status_code, 200)

    def test_logout_flushes_session_and_replayed_cookie_fails(self):
        self.login()
        old_key = self.client.cookies[settings.SESSION_COOKIE_NAME].value
        response = post(self.client, LOGOUT, {}, csrf_token(self.client))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"message": "Logged out successfully."})
        self.assertFalse(Session.objects.filter(session_key=old_key).exists())
        self.assertEqual(self.client.get(ME).status_code, 403)
        self.client.cookies[settings.SESSION_COOKIE_NAME] = old_key
        self.assertEqual(self.client.get(ME).status_code, 403)

    def test_get_cannot_log_out_or_change_login(self):
        self.login()
        for url in (LOGOUT, LOGIN, REGISTER):
            self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.client.get(ME).status_code, 200)

    def test_login_cannot_assign_privileges(self):
        response = self.login(is_staff=True, is_superuser=True, role="admin")
        self.assertEqual(response.json()["role"], "buyer")
        self.buyer.refresh_from_db()
        self.assertFalse(self.buyer.is_staff or self.buyer.is_superuser)


class ConcurrentRegistrationTests(TransactionTestCase):
    """Force both requests past serializer checks before either inserts its account."""

    def race(self, first, second, field):
        """Use separate PostgreSQL connections with a bounded wait at the insert."""
        ready = Barrier(2, timeout=10)
        create_user = User.objects.create_user

        def synchronized_create(**data):
            with connection.cursor() as cursor:
                cursor.execute("SET LOCAL lock_timeout = '10s'")
                cursor.execute("SET LOCAL statement_timeout = '15s'")
            ready.wait()
            return create_user(**data)

        def register(data):
            try:
                client = APIClient(enforce_csrf_checks=True)
                response = post(client, REGISTER, data, csrf_token(client))
                return response.status_code, response.json()
            finally:
                connections.close_all()

        with patch.object(User.objects, "create_user", synchronized_create):
            with ThreadPoolExecutor(max_workers=2) as pool:
                tasks = [pool.submit(register, data) for data in (first, second)]
                results = [task.result(timeout=20) for task in tasks]

        self.assertCountEqual([code for code, body in results], [201, 400])
        self.assertEqual(set(dict(results)[400]), {field})
        self.assertEqual(User.objects.count(), 1)
        self.assertFalse(User.objects.get().is_staff)

    def test_simultaneous_case_variant_email(self):
        duplicate = registration_data(email="ALEX@example.com", username=None)
        self.race(registration_data(), duplicate, "email")

    def test_simultaneous_same_username(self):
        self.race(registration_data(), registration_data(email="other@example.com"), "username")


class BrowserSessionTests(LiveServerTestCase):
    """Exercise the HTTP server on loopback with real Set-Cookie headers and a cookie jar."""

    def test_browser_flow(self):
        browser = build_opener(HTTPCookieProcessor(CookieJar()))

        def request(path, data=None, token=None):
            headers = {"Origin": self.live_server_url}
            if token:
                headers["X-CSRFToken"] = token
            body = None
            if data is not None:
                headers["Content-Type"] = "application/json"
                body = json.dumps(data).encode()
            req = Request(self.live_server_url + path, data=body, headers=headers)
            try:
                response = browser.open(req, timeout=10)
            except HTTPError as error:
                response = error
            with response:
                return response.status, json.load(response)

        data = registration_data()
        token = request(CSRF)[1]["csrf_token"]
        self.assertEqual(request(REGISTER, data)[0], 403)
        self.assertEqual(request(REGISTER, {**data, "is_staff": True}, token)[0], 400)
        code, identity = request(REGISTER, data, token)
        self.assertEqual(code, 201)
        self.assertEqual(identity["role"], "buyer")
        self.assertEqual(request(ME)[0], 403)
        credentials = {"email": data["email"], "password": data["password"]}
        self.assertEqual(request(LOGIN, credentials)[0], 403)
        self.assertEqual(request(LOGIN, credentials, token), (200, identity))
        self.assertEqual(request(ME), (200, identity))
        self.assertEqual(request(LOGOUT, {}, token)[0], 403)
        fresh_token = request(CSRF)[1]["csrf_token"]
        self.assertEqual(request(LOGOUT, {}, fresh_token)[0], 200)
        self.assertEqual(request(ME)[0], 403)
        self.assertFalse(Session.objects.exists())
