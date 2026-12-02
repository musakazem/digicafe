"""Estimated calories for the demo dishes, per plate as the cafeteria serves it.

Rough figures for typical Bangladeshi portions (a plate of rice is about 250 g cooked), meant to
give students a ballpark. Admins can enter better numbers when they add a dish.
"""

DEMO_CALORIES = {
    'Paratha with Dal': 450,
    'Khichuri with Egg': 520,
    'Bread & Omelette': 380,
    'Luchi with Aloo Dum': 480,
    'Chicken Biryani': 750,
    'Rice with Chicken Curry': 650,
    'Rice with Fish Curry': 580,
    'Vegetable Thali': 550,
    'Beef Tehari': 720,
    'Rice with Dal & Bhaji': 520,
    'Morog Polao': 780,
    'Rice with Egg Curry': 600,
    'Beef Khichuri': 700,
    'Rice with Beef Bhuna': 720,
    'Shorshe Ilish with Rice': 680,
    'Chicken Fried Rice': 620,
    'Singara': 150,
    'Milk Tea': 90,
    'Chap': 480,
}

_BY_FOLDED_NAME = {name.casefold(): kcal for name, kcal in DEMO_CALORIES.items()}


def calories_for_name(name: str) -> int | None:
    """The estimate for a dish name (case-insensitive), if it's one of the demo dishes."""
    return _BY_FOLDED_NAME.get(' '.join(name.split()).casefold())
