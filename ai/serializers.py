"""DRF request validation and strict, independently validated model output."""

from typing import Literal

from django.core.exceptions import ValidationError as TagError
from pydantic import BaseModel, ConfigDict, field_validator
from rest_framework import serializers

from catalogue.models import normalize_tags
from config.api import RequestSerializer


class ListingRequestSerializer(RequestSerializer):
    """Only accept a short text description, never arbitrary generation options."""

    product_information = serializers.CharField(max_length=4000, trim_whitespace=True)

    def validate_product_information(self, value):
        """DRF also coerces numbers to text, which this endpoint should reject."""
        if not isinstance(self.initial_data["product_information"], str):
            raise serializers.ValidationError("Enter product information as text.")
        return value


class StructuredData(BaseModel):
    """Forbid unexpected keys at every depth and reject blank strings after trimming."""

    model_config = ConfigDict(
        extra="forbid", strict=True, str_strip_whitespace=True, str_min_length=1,
    )

    @field_validator("*", mode="after")
    @classmethod
    def reject_null_bytes(cls, value):
        """PostgreSQL cannot store null bytes in text or JSON strings."""
        if isinstance(value, str) and "\x00" in value:
            raise ValueError("Invalid text")
        return value


class Specification(StructuredData):
    """Key/value entries give the model a fixed schema even for dynamic attributes."""

    key: str
    value: str


class ListingSuggestion(StructuredData):
    """All keys are required, with null reserved for unsupported scalar facts."""

    name: str | None
    description: str | None
    category: Literal[
        "String Instruments", "Percussion Instruments", "Keyboard Instruments", "Wind Instruments",
    ] | None
    specifications: list[Specification]
    tags: list[str]

    @field_validator("name")
    @classmethod
    def validate_name(cls, value):
        """Enforce the existing Product title limit before returning suggestions."""
        if value is not None and len(value) > 200:
            raise ValueError("Title too long")
        return value

    @field_validator("specifications")
    @classmethod
    def validate_specifications(cls, entries):
        """Prevent conflicting entries from silently overwriting one another."""
        if len({entry.key.casefold() for entry in entries}) != len(entries):
            raise ValueError("Duplicate specification")
        return entries

    @field_validator("tags")
    @classmethod
    def validate_tags(cls, tags):
        """Apply the product rules and reject a malformed provider response."""
        try:
            unique = normalize_tags(tags)
        except TagError as error:
            raise ValueError("Invalid tags") from error
        if len(unique) != len(tags):
            raise ValueError("Duplicate tags")
        return unique


class ProductQuestionSerializer(RequestSerializer):
    """Accept only a question. Product facts and identifiers cannot come from the body."""

    question = serializers.CharField(max_length=500, trim_whitespace=True)

    def validate_question(self, value):
        """Reject numeric coercion and count whitespace toward the input limit."""
        original = self.initial_data["question"]
        if not isinstance(original, str) or len(original) > 500:
            raise serializers.ValidationError("Enter a question of up to 500 characters.")
        return value


class ProductAnswer(StructuredData):
    """Require a single nonblank answer, with no extra model-generated fields."""

    answer: str

    @field_validator("answer")
    @classmethod
    def validate_answer(cls, value):
        """Enforce a concise answer independently of the provider's token limit."""
        if len(value) > 1500:
            raise ValueError("Answer too long")
        return value
