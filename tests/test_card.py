import pytest
from PIL import Image

from measybot import card
from measybot.card import CardRecipe

ENTRY = {
    "title": "Sticky Hoisin Beef Flatbreads", "subtitle": "Quick, easy and packed with flavour!",
    "serves": 4, "prep_mins": 10, "cook_mins": 15, "calories": 520,
    "ingredients": [{"item": "beef mince", "qty": "500g", "price": 2.99},
                    {"item": "flatbreads", "qty": "4", "price": 0.85},
                    {"item": "red onion", "qty": "1", "price": 0.69},
                    {"item": "hoisin sauce", "qty": "200g", "price": 1.09},
                    {"item": "salt & pepper", "qty": None, "price": 0.05}],
    "method": [{"title": "Cook the beef", "text": "Fry the mince until browned."},
               {"title": "Make the sauce", "text": "Stir in the hoisin and simmer until sticky."},
               {"title": "Warm the flatbreads", "text": "Heat in a dry pan for a minute."},
               {"title": "Assemble", "text": "Top with the beef and onion."}],
    "tip": "Swap the beef for Quorn mince for a cheaper option.",
}
PHOTO = Image.new("RGB", (1536, 1024), (180, 120, 70))


def test_total_is_the_sum_of_the_ingredients():
    r = CardRecipe.from_dict(ENTRY)
    assert r.total == 5.67 and r.per_serving == 1.42


def test_no_total_when_a_price_is_missing():
    d = dict(ENTRY, ingredients=ENTRY["ingredients"] + [{"item": "coriander", "qty": None, "price": None}])
    assert CardRecipe.from_dict(d).total is None


def test_render_size():
    img = card.render(CardRecipe.from_dict(ENTRY), PHOTO)
    assert img.size == (1080, 1920) and img.mode == "RGB"


def test_short_recipe_gets_the_biggest_photo():
    # with little text the layout uses the tallest photo (760 px): the photo colour fills that band
    img = card.render(CardRecipe.from_dict(ENTRY), PHOTO)
    column = [img.getpixel((540, y)) for y in range(0, 1920, 10)]
    photo_rows = sum(1 for p in column if p == (180, 120, 70))
    assert photo_rows * 10 >= 700


def test_too_long_recipe_raises():
    d = dict(ENTRY, method=[{"title": "Step", "text": "word " * 60}] * 5)
    with pytest.raises(ValueError):
        card.render(CardRecipe.from_dict(d), PHOTO)


def test_light_card_for_real_dishes():
    from measybot import card, library, photos
    lib = library.load()
    for group in sorted(lib)[:12]:
        shots = photos.photos_for(group)
        if not shots:
            continue
        img = card.render_light(card.CardRecipe.from_dict(lib[group]), Image.open(shots[0]))
        assert img.size == (card.W, card.H)


def test_long_text_shrinks_and_is_never_cut():
    from measybot import card
    title = "Slow Cooked Mediterranean Chicken Chorizo Gnocchi Traybake With Halloumi"
    tip = "Use leftover roast chicken to save time, " * 3 + "and freeze any extra portions for later on"
    for text, path, size, low, width in ((title, card.FRAUNCES, 104, 40, card.W - 2 * card.M),
                                         (title, card.FRAUNCES, 50, 30, 756), (tip, card.SANS, 27, 16, 636)):
        lines, f, _ = card.fit_lines(text, path, size, low, width, 2)
        assert " ".join(lines) == " ".join(text.split())
        assert len(lines) <= 2 and all(f.getlength(l) <= width for l in lines)
