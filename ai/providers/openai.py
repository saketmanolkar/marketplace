"""OpenAI Responses adapter with a single bounded request per operation."""

from django.conf import settings
from openai import APITimeoutError, OpenAI, OpenAIError, RateLimitError

from .base import ProviderError


class OpenAIProvider:
    """Keep SDK-specific options and failure handling out of listing logic."""

    def generate(self, *, instructions, user_input, schema):
        """Request a strict schema without tools, stored responses or automatic retries."""
        if not settings.OPENAI_API_KEY or not settings.OPENAI_MODEL:
            raise ProviderError("unavailable")
        try:
            timeout = float(settings.AI_TIMEOUT)
            if not 0 < timeout <= 60:
                timeout = 30
        except (TypeError, ValueError):
            timeout = 30

        try:
            with OpenAI(api_key=settings.OPENAI_API_KEY, timeout=timeout, max_retries=0) as client:
                response = client.responses.create(
                    model=settings.OPENAI_MODEL,
                    instructions=instructions,
                    input=user_input,
                    store=False,
                    max_output_tokens=2000,
                    text={"format": {
                        "type": "json_schema", "name": schema.__name__,
                        "strict": True, "schema": schema.model_json_schema(),
                    }},
                )
        except APITimeoutError:
            raise ProviderError("timeout") from None
        except RateLimitError:
            raise ProviderError("rate_limited") from None
        except (OpenAIError, ValueError):
            # Authentication, configuration and transport diagnostics stay private.
            raise ProviderError("unavailable") from None

        if response.status != "completed":
            raise ProviderError("invalid_response")
        for item in response.output:
            if item.type == "message" and any(part.type == "refusal" for part in item.content):
                raise ProviderError("refused")
        if not response.output_text:
            raise ProviderError("invalid_response")
        return response.output_text
