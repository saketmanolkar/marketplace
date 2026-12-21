"""Small provider contract shared by structured AI features."""

from typing import Protocol

from pydantic import BaseModel


class ProviderError(Exception):
    """Carry only a public error code, never a vendor response or credential."""


class Provider(Protocol):
    """Accept trusted instructions and untrusted input as separate arguments."""

    def generate(self, *, instructions: str, user_input: str, schema: type[BaseModel]) -> str:
        """Return structured JSON for independent validation by the calling service."""
        ...
