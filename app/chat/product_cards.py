"""Product cards: find the products that a reply names, and shape them for the website."""


def _normalise(text: str) -> str:
    return " ".join(text.lower().replace("’", "'").split())


def _name_variants(product: dict) -> set[str]:
    """The reply may shorten a catalogue name, e.g. drop " by <Brand>" or a
    leading brand. Variants under 8 characters are too generic to match on."""
    metadata = product.get("metadata") or {}
    name = _normalise(metadata.get("name") or "")
    brand = _normalise(metadata.get("brand") or "")
    variants = {name, name.split(" by ")[0]}
    if brand and name.startswith(brand + " "):
        variants.add(name[len(brand) + 1:])
    return {v.strip() for v in variants if len(v.strip()) >= 8}


def mentioned_products(products: list, reply: str) -> list:
    text = _normalise(reply)
    return [p for p in products if any(v in text for v in _name_variants(p))]


def product_card(product: dict) -> dict:
    metadata = product.get("metadata") or {}
    return {
        "id": product.get("id"),
        "name": metadata.get("name") or "",
        "brand": metadata.get("brand") or "",
        "category": metadata.get("category") or "",
        "primary_focus": metadata.get("primary_focus") or "",
        "url": metadata.get("product_url") or "",      # the shop page, so the website can link it
        "image": metadata.get("image_url") or "",
    }
