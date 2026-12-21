"""Validate public account requests and expose only the intended identity fields."""

from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from rest_framework import serializers

from .models import User


class PasswordField(serializers.CharField):
    """Preserve spaces and reject JSON numbers instead of converting them to passwords."""

    def __init__(self, **kwargs):
        super().__init__(write_only=True, trim_whitespace=False, **kwargs)

    def to_internal_value(self, data):
        if not isinstance(data, str):
            self.fail("invalid")
        return super().to_internal_value(data)


class AccountSerializer(serializers.ModelSerializer):
    """Return the same public account shape for registration, login and session lookup."""

    role = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ("id", "email", "username", "role")
        read_only_fields = fields

    def get_role(self, user):
        """Describe the account for display. Django permissions still control access."""
        return "admin" if user.is_staff or user.is_superuser else "buyer"


class RegistrationSerializer(serializers.ModelSerializer):
    """Validate a regular customer without accepting any administrative fields."""

    password = PasswordField(max_length=4096)
    confirm_password = PasswordField(max_length=4096)

    class Meta:
        model = User
        # The existing manager and database both require the customer's real name fields.
        fields = ("email", "username", "first_name", "last_name", "password", "confirm_password")
        # Check uniqueness after the manager's normalization, including mixed-case email.
        extra_kwargs = {
            "email": {"validators": []},
            "username": {"validators": [UnicodeUsernameValidator()]},
        }

    def _check_duplicates(self, data):
        """Use the same field errors before insertion and after a concurrent conflict."""
        if User.objects.filter(email__iexact=data["email"]).exists():
            raise serializers.ValidationError({"email": ["This email is already registered."]})
        username = data.get("username")
        if username and User.objects.filter(username=username).exists():
            raise serializers.ValidationError({"username": ["This username is already taken."]})

    def validate(self, attrs):
        """Check password confirmation and Django's configured strength rules."""
        # Reject unexpected input explicitly. Only declared fields can reach create_user().
        if set(self.initial_data) - set(self.fields):
            raise serializers.ValidationError("Only registration fields are accepted.")
        confirmation = attrs.pop("confirm_password")
        if attrs["password"] != confirmation:
            raise serializers.ValidationError({"confirm_password": "Passwords do not match."})

        attrs["email"] = User.objects.normalize_email(attrs["email"])
        # Missing display names use NULL so multiple buyers can leave them blank.
        attrs["username"] = User.normalize_username(attrs.get("username") or "") or None
        self._check_duplicates(attrs)

        # Include the identity fields so Django can reject passwords similar to the user's name.
        candidate = User(
            email=attrs["email"], username=attrs.get("username"),
            first_name=attrs["first_name"], last_name=attrs["last_name"],
        )
        try:
            validate_password(attrs["password"], user=candidate)
        except DjangoValidationError as error:
            raise serializers.ValidationError({"password": error.messages}) from error
        return attrs

    def create(self, validated_data):
        """Use the manager's password hashing and let PostgreSQL settle registration races."""
        try:
            # A failed insert rolls back before we query for the conflicting field.
            with transaction.atomic():
                return User.objects.create_user(**validated_data)
        except DjangoValidationError as error:
            # The manager also checks the normalized values against the model.
            raise serializers.ValidationError(error.message_dict) from error
        except IntegrityError as error:
            # Only handle PostgreSQL unique violations. Other database errors must surface.
            if getattr(error.__cause__, "sqlstate", None) != "23505":
                raise
            self._check_duplicates(validated_data)
            raise


class LoginSerializer(serializers.Serializer):
    """Authenticate through Django's email backend without disclosing account existence."""

    email = serializers.EmailField()
    password = PasswordField()

    def validate(self, attrs):
        """Return the authenticated account without retaining its password in validated data."""
        user = authenticate(request=self.context["request"], **attrs)
        if user is None or not user.is_active:
            raise serializers.ValidationError("Invalid email or password.")
        return {"user": user}
