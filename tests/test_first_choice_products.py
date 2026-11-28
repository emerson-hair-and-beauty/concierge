"""
The curl expert's first-choice rules for reset, scalp, and repair products.

Why: a product with "clarifying" in its name is not always the right reset product,
and the search alone picked one by its name. The expert sets the first products:
- Buildup on the hair: a Detox product that is a shampoo or cleanser, then the other Detox products.
- Buildup on the scalp: the As I Am Dry & Itchy Scalp Care shampoo and conditioner, then the other Detox products.
- A sensitive scalp: the As I Am Dry & Itchy Scalp Care shampoo and conditioner only.
- Minerals: the chelating Come Clean shampoo, matched by catalogue identity, not name text.
- Repair: the Blueberry Bliss Reparative Mask, then the Innersense Repair Mask.

Run from the project root: python tests/test_first_choice_products.py
"""
import sys

sys.path.insert(0, ".")
from app.services.decision_state.pipeline import (
    _MINERAL_FIRST_CHOICE_FILTER,
    _first_choice_products,
    _mentions_scalp,
)


def product(name, category, sku="", variant_id="", flags=None):
    return {"id": name, "metadata": {
        "name": name, "category": category, "sku": sku, "variant_id": variant_id,
        "flags": flags or [],
    }}


CATALOG = [
    product("Innersense Detox Hair Mask", "Detox"),
    product("Innersense Detox Hair Mask (2 oz)", "Detox"),
    product("Miche Detox Gentle Clarifying Shampoo", "Detox"),
    # Come Clean has a name a future chelating product would not share.
    # The match must come from the SKU/variant id, not the name.
    product("Kinky-Curly Come Clean Shampoo", "Cleanser", sku="KIC-CURS-237", variant_id="37113180094661"),
    product("Some Brand Clarifying Shampoo", "Cleanser"),          # "clarifying" in the name, but not Detox
    product("As I Am Dry & Itchy Scalp Care Conditioner", "Instant Conditioner"),
    product("As I Am Dry & Itchy Scalp Care Leave-in Conditioner", "Leave In"),
    product("As I Am Dry & Itchy Scalp Care Shampoo", "Cleanser"),
    product("Curls Blueberry Bliss Reparative Mask", "Deep Conditioner",
            sku="CUB-RHW-237", variant_id="55424811237754"),
    product("Innersense Repair Mask", "Treatment", sku="INN-RHM-59", variant_id="56775134314874"),
    product("As I Am Bond Hair Mask", "Deep Conditioner", sku="AIM-BHM-237"),
]


def names(path, scalp, minerals=False):
    return [p["id"] for p in _first_choice_products(CATALOG, path, scalp, minerals=minerals)]


CASES = [
    ("hair buildup: Detox shampoo first, then masks, one size each, no name-only clarifier",
     names("reset_first", False),
     ["Miche Detox Gentle Clarifying Shampoo", "Innersense Detox Hair Mask"]),
    ("scalp buildup: As I Am shampoo, conditioner, then Detox non-shampoos",
     names("reset_first", True),
     ["As I Am Dry & Itchy Scalp Care Shampoo", "As I Am Dry & Itchy Scalp Care Conditioner",
      "Innersense Detox Hair Mask"]),
    ("sensitive scalp: As I Am shampoo and conditioner only, no leave-in, no detox",
     names("scalp_calm_first", False),
     ["As I Am Dry & Itchy Scalp Care Shampoo", "As I Am Dry & Itchy Scalp Care Conditioner"]),
    ("mineral buildup: choose the chelating Come Clean shampoo, not a clarifier",
     names("reset_first", False, minerals=True),
     ["Kinky-Curly Come Clean Shampoo"]),
    ("repair: Blueberry Bliss Reparative Mask first, then Innersense Repair Mask",
     names("repair_first", False),
     ["Curls Blueberry Bliss Reparative Mask", "Innersense Repair Mask"]),
    ("repair does not surface the bond mask as the lead",
     "As I Am Bond Hair Mask" not in names("repair_first", False)[:2],
     True),
    ("mineral candidate query includes Cleanser category",
     _MINERAL_FIRST_CHOICE_FILTER["$or"][1],
     {"category": {"$eq": "Cleanser"}}),
    ("the guest's words decide scalp",
     [_mentions_scalp([{"role": "user", "content": "My SCALP feels coated"}]),
      _mentions_scalp([{"role": "user", "content": "my curls feel coated"},
                       {"role": "assistant", "content": "Is it your scalp?"}])],
     [True, False]),
]

if __name__ == "__main__":
    failed = 0
    for label, got, want in CASES:
        ok = got == want
        failed += not ok
        print(f"{'PASS' if ok else 'FAIL'}  {label}" + ("" if ok else f"\n      got  {got}\n      want {want}"))
    print(f"\n{len(CASES) - failed}/{len(CASES)} passed")
    sys.exit(1 if failed else 0)
