"""Bundled dish photos (menu/static/menu/dishes/) that admins can pick for a new dish.

Every photo is from Wikimedia Commons; the credit fields are what its license asks us to show
alongside it. Most are CC BY-SA, so when we display a photo, show its credit (see `credit_line`).
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class StockPhoto:
    slug: str
    label: str  # the dish it shows; seeded dishes with this name get it automatically
    author: str
    license: str
    source: str  # Wikimedia Commons file page

    @property
    def static_path(self) -> str:
        return f'menu/dishes/{self.slug}.jpg'

    @property
    def credit_line(self) -> str:
        return f'Photo: {self.author}, {self.license}, via Wikimedia Commons'


STOCK_PHOTOS = [
    StockPhoto('paratha-with-dal', 'Paratha with Dal', 'ANKAN', 'CC BY-SA 4.0',
               'https://commons.wikimedia.org/wiki/File:Paratha_with_Dal_%26_Vegetables.png'),
    StockPhoto('khichuri-with-egg', 'Khichuri with Egg', 'Ferdous', 'CC BY-SA 3.0',
               'https://commons.wikimedia.org/wiki/File:Khichuri_with_egg_fry.jpg'),
    StockPhoto('bread-and-omelette', 'Bread & Omelette', 'Gannu03', 'CC BY-SA 4.0',
               'https://commons.wikimedia.org/wiki/File:Bread_omelette_4.jpg'),
    StockPhoto('luchi-with-aloo-dum', 'Luchi with Aloo Dum', 'SaranikaC', 'CC BY-SA 4.0',
               'https://commons.wikimedia.org/wiki/File:Luchi_Alur_Dam.jpg'),
    StockPhoto('chicken-biryani', 'Chicken Biryani', 'Subhrajyoti07', 'CC BY-SA 4.0',
               'https://commons.wikimedia.org/wiki/File:A_home_made_plate_of_mutton_biryani_served_with_chicken_kassa_cooked_in_the_bengali_style.jpg'),
    StockPhoto('rice-with-chicken-curry', 'Rice with Chicken Curry', 'Antik Jana', 'CC BY-SA 4.0',
               'https://commons.wikimedia.org/wiki/File:Traditional_Bengali_Cuisine_with_Bengali_styled_cooked_Chicken_Curry.jpg'),
    StockPhoto('rice-with-fish-curry', 'Rice with Fish Curry', 'senguptahirok', 'CC BY-SA 4.0',
               'https://commons.wikimedia.org/wiki/File:Rohu_fish_curry_(%27Rui_maach%27_in_Bengali).JPG'),
    StockPhoto('vegetable-thali', 'Vegetable Thali', 'Chaitali Sarkar', 'CC BY-SA 4.0',
               'https://commons.wikimedia.org/wiki/File:Traditional_Bengali_Thali_(veg).jpg'),
    StockPhoto('beef-tehari', 'Beef Tehari', 'Miansari66', 'CC0',
               'https://commons.wikimedia.org/wiki/File:Tehri_With_Kachumbar_Salad.JPG'),
    StockPhoto('rice-with-dal-and-bhaji', 'Rice with Dal & Bhaji', 'Moheen Reeyad', 'CC BY-SA 4.0',
               'https://commons.wikimedia.org/wiki/File:Bengali_dishes,_Gagan_Assam_Bengal_Restaurant_(01).jpg'),
    StockPhoto('morog-polao', 'Morog Polao', 'Great Hero32', 'CC BY-SA 4.0',
               'https://commons.wikimedia.org/wiki/File:Morog_Polao_1.jpg'),
    StockPhoto('rice-with-egg-curry', 'Rice with Egg Curry', 'Choudhuryabir', 'CC BY-SA 4.0',
               'https://commons.wikimedia.org/wiki/File:Egg_Curry.jpg'),
    StockPhoto('beef-khichuri', 'Beef Khichuri', 'Sm faysal', 'CC BY-SA 4.0',
               'https://commons.wikimedia.org/wiki/File:Khichuri_with_beef_cucumber_eggplant_fry_%26_lemon_from_Bangladesh.jpg'),
    StockPhoto('rice-with-beef-bhuna', 'Rice with Beef Bhuna', 'Munni Akter Mim', 'CC BY-SA 4.0',
               'https://commons.wikimedia.org/wiki/File:%E0%A6%97%E0%A6%B0%E0%A7%81%E0%A6%B0_%E0%A6%9D%E0%A6%BE%E0%A6%B2_%E0%A6%AD%E0%A7%81%E0%A6%A8%E0%A6%BE.jpg'),
    StockPhoto('shorshe-ilish-with-rice', 'Shorshe Ilish with Rice', 'Marajozkee', 'CC BY-SA 4.0',
               'https://commons.wikimedia.org/wiki/File:Shorshe_Ilish_Maach.jpg'),
    StockPhoto('chicken-fried-rice', 'Chicken Fried Rice', 'Andy Li', 'CC0',
               'https://commons.wikimedia.org/wiki/File:Chicken_fried_rice_-_Stir_Fry_by_CK_2023-12-02.jpg'),
    StockPhoto('singara', 'Singara', 'Ferdous', 'CC BY-SA 3.0',
               'https://commons.wikimedia.org/wiki/File:Singara_with_sliced_onions_.jpg'),
    StockPhoto('milk-tea', 'Milk Tea', 'Gaurav Dhwaj Khadka', 'CC BY-SA 4.0',
               'https://commons.wikimedia.org/wiki/File:Milk_Tea_1.jpg'),
    StockPhoto('chap', 'Chap', 'Moumita das21', 'CC BY-SA 4.0',
               'https://commons.wikimedia.org/wiki/File:HOME_MADE_CHICKEN_CHAP,SILIGURI.jpg'),
]

BY_SLUG = {photo.slug: photo for photo in STOCK_PHOTOS}


def photo_for_name(name: str) -> StockPhoto | None:
    """The bundled photo whose label matches a dish name (case-insensitive), if any."""
    wanted = ' '.join(name.split()).casefold()
    return next((p for p in STOCK_PHOTOS if p.label.casefold() == wanted), None)
