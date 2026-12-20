from django.contrib.auth.models import AbstractUser, UserManager as DjangoUserManager
from django.db import models
from django.db.models.functions import Lower


class UserManager(DjangoUserManager):
    @classmethod
    def normalize_email(cls, email):
        # Both parts of the address are case-insensitive for this application.
        return (email or "").strip().lower()

    def _create_user_object(self, username, email, password, **extra_fields):
        # Django shares this step across sync and async user and superuser creation.
        username = (username or "").strip()
        if not (email or "").strip():
            raise ValueError("An email address is required.")
        for field in ("first_name", "last_name"):
            value = (extra_fields.get(field) or "").strip()
            if not value:
                raise ValueError(f"{field} is required.")
            extra_fields[field] = value

        if extra_fields.get("is_superuser"):
            extra_fields.setdefault("role", User.Role.SELLER)
        user = super()._create_user_object(username, email, password, **extra_fields)
        user.full_clean(validate_unique=False, validate_constraints=False)
        return user


class User(AbstractUser):
    class Role(models.TextChoices):
        BUYER = "BUYER", "Buyer"
        SELLER = "SELLER", "Seller"

    email = models.EmailField("email address", unique=True)
    first_name = models.CharField(max_length=150)
    last_name = models.CharField(max_length=150)
    role = models.CharField(max_length=6, choices=Role, default=Role.BUYER)

    USERNAME_FIELD = "username"
    REQUIRED_FIELDS = ["email", "first_name", "last_name"]

    objects = UserManager()

    class Meta(AbstractUser.Meta):
        # Database-level constraints, enforced independently of model validation.
        constraints = [
            # Case-insensitive uniqueness on email.
            models.UniqueConstraint(Lower("email"), name="users_email_ci_unique"),
            # Reject blank username, email, first name, or last name.
            models.CheckConstraint(
                condition=(
                    ~models.Q(username="")
                    & ~models.Q(email="")
                    & ~models.Q(first_name="")
                    & ~models.Q(last_name="")
                ),
                name="users_identity_fields_nonempty",
            ),
        ]

    def save(self, **kwargs):
        self.email = UserManager.normalize_email(self.email)
        super().save(**kwargs)
