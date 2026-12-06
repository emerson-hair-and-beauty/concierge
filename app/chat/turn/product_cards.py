"""Product cards: find the products that a reply names, and shape them for the website."""
import re
import unicodedata
from typing import Dict, List

from app.chat.models import Product


def _normalise(text: str) -> str:
    # Strip combining marks (so NFC "Crème", NFD "Crème", and plain "Creme"
    # all match) as well as trademark marks and curly apostrophes.
    decomposed = unicodedata.normalize("NFD", text)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    cleaned = (
        stripped.lower()
        .replace("’", "'")
        .replace("‘", "'")
        .replace("™", "")
        .replace("®", "")
    )
    return " ".join(cleaned.split())


def _without_size(name: str) -> str:
    # The catalogue puts the size in brackets at the end, e.g. "(4 oz)". A reply
    # seldom repeats it.
    return re.sub(r"\s*\([^()]*\)$", "", name)


def _name_variants(product: Product) -> set[str]:
    """The reply may shorten a catalogue name, e.g. drop the size, " by <Brand>"
    or a leading brand. Variants under 8 characters are too generic to match on."""
    brand = _normalise(product.metadata.brand)
    variants = set()
    full = _normalise(product.metadata.name)
    for name in {full, _without_size(full)}:
        variants |= {name, name.split(" by ")[0]}
        if brand and name.startswith(brand + " "):
            variants.add(name[len(brand) + 1:])
    return {v.strip() for v in variants if len(v.strip()) >= 8}


def mentioned_products(products: List[Product], reply: str) -> List[Product]:
    text = _normalise(reply)
    return [p for p in products if any(v in text for v in _name_variants(p))]


def product_card(product: Product) -> Dict[str, str]:
    metadata = product.metadata
    return {
        "id": product.id,
        "name": metadata.name,
        "brand": metadata.brand,
        "category": metadata.category,
        "primary_focus": metadata.primary_focus,
        "url": metadata.product_url,      # the shop page, so the website can link it
        "image": metadata.image_url,
    }
