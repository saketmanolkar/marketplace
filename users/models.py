# Extend Django's account and manager classes to retain password and permission handling.
from django.contrib.auth.models import AbstractUser, UserManager as DjangoUserManager
# Apply Django's username rules when a customer supplies a display name.
from django.contrib.auth.validators import UnicodeUsernameValidator
# Use Lower in both the login query and the database uniqueness constraint.
from django.db import models
from django.db.models.functions import Lower


class UserManager(DjangoUserManager):
    @classmethod
    def normalize_email(cls, email):
        # Both parts of the address are case-insensitive for this application.
        return (email or "").strip().lower()

    # Django calls these lookups for login. Match the unique index on lower(email).
    def _by_email(self, email):
        return self.alias(login_email=Lower("email")).filter(
            login_email=self.normalize_email(email)
        )

    # Django calls the lookup argument username even when the sign-in field is email.
    def get_by_natural_key(self, username):
        return self._by_email(username).get()

    async def aget_by_natural_key(self, username):
        return await self._by_email(username).aget()

    def _create_user_object(self, username, email, password, **extra_fields):
        # Both sync and async creation use this validation before saving.
        email = self.normalize_email(email)
        if not email:
            raise ValueError("An email address is required.")
        for field in self.model.REQUIRED_FIELDS:
            value = (extra_fields.get(field) or "").strip()
            if not value:
                raise ValueError(f"{field} is required.")
            extra_fields[field] = value

        username = self.model.normalize_username((username or "").strip()) or None
        user = self.model(email=email, username=username, **extra_fields)
        # Hash supplied passwords and mark accounts without a password as unusable for password login.
        user.set_password(password)
        user.full_clean(validate_unique=False, validate_constraints=False)
        return user

    # Accept email first while keeping Django's staff and superuser checks.
    def create_user(self, email, password=None, *, username=None, **extra_fields):
        return super().create_user(username, email, password, **extra_fields)

    # Mark write methods so the Django template engine will not call them during rendering.
    create_user.alters_data = True

    async def acreate_user(self, email, password=None, *, username=None, **extra_fields):
        return await super().acreate_user(username, email, password, **extra_fields)

    acreate_user.alters_data = True

    def create_superuser(self, email, password=None, *, username=None, **extra_fields):
        return super().create_superuser(username, email, password, **extra_fields)

    create_superuser.alters_data = True

    async def acreate_superuser(self, email, password=None, *, username=None, **extra_fields):
        return await super().acreate_superuser(username, email, password, **extra_fields)

    acreate_superuser.alters_data = True


class User(AbstractUser):
    # PostgreSQL allows multiple NULLs while keeping supplied display names unique.
    username = models.CharField(
        max_length=150,
        blank=True,
        null=True,
        unique=True,
        validators=[UnicodeUsernameValidator()],
        help_text="Optional display name. Use your email address to sign in.",
        error_messages={"unique": "A user with that username already exists."},
    )
    email = models.EmailField("email address", unique=True)
    first_name = models.CharField(max_length=150)
    last_name = models.CharField(max_length=150)

    # Authentication uses email. The superuser command also prompts for both names.
    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["first_name", "last_name"]

    objects = UserManager()

    class Meta(AbstractUser.Meta):
        # Database-level constraints, enforced independently of model validation.
        constraints = [
            # Case-insensitive uniqueness on email.
            models.UniqueConstraint(Lower("email"), name="users_email_ci_unique"),
            # Email and both names are required for every account.
            models.CheckConstraint(
                condition=(
                    ~models.Q(email="")
                    & ~models.Q(first_name="")
                    & ~models.Q(last_name="")
                ),
                name="users_identity_fields_nonempty",
            ),
        ]

    def save(self, **kwargs):
        self.email = UserManager.normalize_email(self.email)
        # Store missing display names as NULL so several accounts can leave this field blank.
        self.username = (self.username or "").strip() or None
        super().save(**kwargs)
