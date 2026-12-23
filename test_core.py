import unittest

import core

SRC = {"http://a": "CeraVe Foaming Cleanser: Niacinamide soothes skin. Narxi 189 000 so'm, sotuvchi Beauty UZ. "
                   "Great for oily skin, I love it! - Anna"}


class T(unittest.TestCase):
    def test_norm(self):
        self.assertEqual(core.norm("  It’s  A\nTEST "), "it's a test")

    def test_ingredient_ok_and_unverified_claim(self):
        it = [{"name": "Niacinamide", "source_url": "http://a",
               "function": {"text": "soothes", "quote": "Niacinamide soothes skin"},
               "benefit": {"text": "x", "quote": "made up quote text"}, "harm": {}}]
        r = core.verify_ingredients(it, SRC)
        self.assertEqual(r[0]["function"], "soothes")
        self.assertEqual(r[0]["benefit"], core.NOT_FOUND)
        self.assertEqual(r[0]["harm"], core.NOT_FOUND)

    def test_fabricated_ingredient_dropped(self):
        it = [{"name": "Retinol", "source_url": "http://a"}]
        self.assertEqual(core.verify_ingredients(it, SRC), [])

    def test_review_fabricated_rejected_and_author(self):
        it = [{"sentiment": "positive", "quote": "Great for oily skin, I love it!", "author": "Anna", "source_url": "http://a"},
              {"sentiment": "negative", "quote": "Terrible stuff burned my face", "author": "Bob", "source_url": "http://a"}]
        r = core.verify_reviews(it, SRC)
        self.assertEqual(len(r["positive"]), 1)
        self.assertEqual(r["negative"], [])
        r2 = core.verify_reviews([dict(it[0], author="Zed")], SRC)
        self.assertEqual(r2["positive"][0]["author"], core.NOT_FOUND)

    def test_price(self):
        good = {"price": 189000, "currency": "UZS", "seller": "Beauty UZ",
                "quote": "Narxi 189 000 so'm", "source_url": "http://a"}
        bad = dict(good, price=99000)
        self.assertEqual(len(core.verify_prices([good, bad], SRC)), 1)
        self.assertEqual(core.verify_prices([dict(good, currency="USD")], SRC), [])

    def test_empty(self):
        self.assertEqual(core.summarize({"positive": [], "negative": []}), core.NOT_FOUND)


if __name__ == "__main__":
    unittest.main()
