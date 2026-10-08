"""Merchant categories supported by the fraud-detection model.

The stored values must remain identical to the model's category vocabulary.
Point-of-sale categories are intentionally excluded because VeloraGate handles
online payments in this project.
"""


MERCHANT_BUSINESS_TYPES = (
    ("entertainment", "Entertainment"),
    ("food_dining", "Food & Dining"),
    ("gas_transport", "Gas & Transport"),
    ("grocery_net", "Grocery"),
    ("health_fitness", "Health & Fitness"),
    ("home", "Home"),
    ("kids_pets", "Kids & Pets"),
    ("misc_net", "Miscellaneous (Online)"),
    ("personal_care", "Personal Care"),
    ("shopping_net", "Shopping (Online)"),
    ("travel", "Travel"),
)

MERCHANT_BUSINESS_TYPE_VALUES = frozenset(
    value for value, _label in MERCHANT_BUSINESS_TYPES
)
MERCHANT_BUSINESS_TYPE_LABELS = dict(MERCHANT_BUSINESS_TYPES)


def is_valid_merchant_business_type(value: str) -> bool:
    return value in MERCHANT_BUSINESS_TYPE_VALUES
