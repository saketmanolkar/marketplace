"""Generate listing suggestions and product answers without persisting AI data."""

import json

from django.conf import settings
from pydantic import ValidationError

from catalogue.models import CategoryName

from .prompts import PRODUCT_QA_SYSTEM_PROMPT, SELLER_LISTING_SYSTEM_PROMPT
from .providers.base import Provider, ProviderError
from .serializers import ListingSuggestion, ProductAnswer


def get_provider() -> Provider:
    """Load only the configured adapter when AI is actually requested."""
    if settings.AI_PROVIDER == "openai":
        from .providers.openai import OpenAIProvider

        return OpenAIProvider()
    raise ProviderError("unavailable")


def generate_listing(product_information):
    """Validate even strict provider output before mapping entries to catalogue JSON."""
    raw = get_provider().generate(
        instructions=SELLER_LISTING_SYSTEM_PROMPT,
        user_input=product_information,
        schema=ListingSuggestion,
    )
    try:
        suggestion = ListingSuggestion.model_validate_json(raw)
    except (ValidationError, TypeError):
        raise ProviderError("invalid_response") from None
    return {
        "name": suggestion.name,
        "description": suggestion.description,
        "category": suggestion.category,
        "specifications": {entry.key: entry.value for entry in suggestion.specifications},
        "tags": suggestion.tags,
    }


def public_specifications(value):
    """Exclude private or transactional keys even inside seller-defined JSON groups."""
    if isinstance(value, list):
        return [public_specifications(entry) for entry in value]
    if not isinstance(value, dict):
        return value

    result = {}
    for key, entry in value.items():
        normalized = "".join(char for char in key.casefold() if char.isalnum())
        # Match stock as a field prefix so instrument details like "Headstock" survive.
        if normalized.startswith(("stock", "quantity", "metadata")) or any(term in normalized for term in (
            "price", "reserve", "auction", "bidder", "winner", "currentbid", "minimumincrement",
            "inventory", "availablequantity", "availableunits", "instock", "customer", "email", "admin", "permission",
            "private", "password", "token", "internal", "userid", "productid",
        )):
            continue
        result[key] = public_specifications(entry)
    return result


def answer_product_question(product, question):
    """Send only public facts and this question as data, separate from trusted instructions."""
    facts = {
        "name": product["name"],
        "category": CategoryName(product["category__name"]).label,
        "description": product["description"],
        "specifications": public_specifications(product["specifications"]),
        "tags": product["tags"],
    }
    raw = get_provider().generate(
        instructions=PRODUCT_QA_SYSTEM_PROMPT,
        user_input=json.dumps({"product": facts, "question": question}, ensure_ascii=False),
        schema=ProductAnswer,
    )
    try:
        return ProductAnswer.model_validate_json(raw).model_dump()
    except (ValidationError, TypeError):
        raise ProviderError("invalid_response") from None
