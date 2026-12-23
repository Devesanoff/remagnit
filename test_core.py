import json
import unittest

import core

SRC = {"http://a": "CeraVe Foaming Cleanser: Niacinamide soothes skin. Narxi 189 000 so'm, sotuvchi Beauty UZ. "
                   "Great for oily skin, I love it! - Anna"}


class T(unittest.TestCase):
    def test_fallback(self):
        calls = []
        class E(Exception):
            code = 503
        class M:
            def generate_content(s, model, contents, config=None):
                calls.append(model)
                if model != "gemini-3.1-flash-lite":
                    raise E("503 UNAVAILABLE")
                return "ok"
        class G:
            models = M()
        core.time_sleep = None
        import time; time.sleep = lambda x: None
        self.assertEqual(core.generate(G(), "x", "p"), "ok")
        self.assertEqual(calls.count("x"), 3)
        self.assertEqual(calls[-1], "gemini-3.1-flash-lite")

    def test_norm(self):
        self.assertEqual(core.norm("  It’s  A\nTEST "), "it's a test")

    def test_ingredient_ok_and_unverified_claim(self):
        it = [{"name": "Niacinamide", "source_url": "http://a", "function": "teriga yordam", "benefit": "", "harm": ""},
              {"name": "Niacinamide", "source_url": "http://a"}]
        r = core.verify_ingredients(it, SRC)
        self.assertEqual(len(r), 1)
        self.assertEqual(r[0]["function"], "teriga yordam")
        self.assertEqual(r[0]["harm"], core.NOT_FOUND)

    def test_fabricated_ingredient_dropped(self):
        it = [{"name": "Retinol", "source_url": "http://a"}]
        self.assertEqual(core.verify_ingredients(it, SRC), [])

    def test_review_fabricated_rejected_and_author(self):
        it = [{"sentiment": "positive", "quote": "Great for oily skin, I love it!", "author": "Anna", "is_customer": True, "translation_uz": "Menga yoqdi", "source_url": "http://a"},
              {"sentiment": "negative", "quote": "Terrible stuff burned my face", "author": "Bob", "source_url": "http://a"}]
        r = core.verify_reviews(it, SRC)
        self.assertEqual(len(r["positive"]), 1)
        self.assertEqual(r["negative"], [])
        self.assertEqual(r["positive"][0]["translation"], "Menga yoqdi")
        self.assertEqual(core.verify_reviews([dict(it[0], is_customer=False)], SRC)["positive"], [])
        r2 = core.verify_reviews([dict(it[0], author="Zed")], SRC)
        self.assertEqual(r2["positive"][0]["author"], core.NOT_FOUND)

    def test_price(self):
        good = {"price": 189000, "currency": "UZS", "seller": "Beauty UZ",
                "quote": "Narxi 189 000 so'm", "source_url": "http://a"}
        bad = dict(good, price=99000)
        self.assertEqual(len(core.verify_prices([good, bad], SRC)), 1)
        self.assertEqual(core.verify_prices([dict(good, currency="USD")], SRC), [])

    def test_min_price_and_groups(self):
        src = {"http://a": "Narxi 1 208 so'm va 189 000 so'm"}
        mk = lambda p, q: {"price": p, "currency": "UZS", "quote": q, "source_url": "http://a"}
        r = core.verify_prices([mk(1208, "Narxi 1 208 so'm"), mk(189000, "189 000 so'm")], src)
        self.assertEqual([x["price"] for x in r], [189000])
        self.assertEqual(core.price_group("https://t.me/x"), "Telegram")
        self.assertEqual(core.price_group("https://www.instagram.com/p/1"), "Instagram")
        self.assertEqual(core.price_group("https://uzum.uz/uz/product/1"), "Uzum Market")
        self.assertEqual(core.price_group("https://shop.uz/a"), "Internet-do'konlar")

    def test_stage_errors_visible(self):
        class Bad:
            def search(self, *a, **k):
                raise RuntimeError("limit key=tvly-SECRET123")
        class G:
            class models:
                @staticmethod
                def generate_content(**k):
                    class R:
                        text = "not json"
                    return R()
        r = core.analyze("X", Bad(), G())
        self.assertEqual(len(r["errors"]), 3)
        self.assertNotIn("SECRET123", " ".join(r["errors"]))
        self.assertIn("Tavily", r["errors"][0])
        class Ok:
            def search(self, *a, **k):
                return {"results": [{"url": "http://a", "content": "text"}]}
        r = core.analyze("X", Ok(), G())
        self.assertTrue(any("JSON" in e for e in r["errors"]))

    def test_ask_accepts_bare_list(self):
        def mk(text):
            class G:
                class models:
                    @staticmethod
                    def generate_content(**k):
                        class R:
                            pass
                        R.text = text
                        return R
            return G()
        item = {"name": "A", "source_url": "u"}
        for txt in (json.dumps([item]), json.dumps({"ingredients": [item]})):
            self.assertEqual(core.ask(mk(txt), "m", core.ING_PROMPT, "X", {"u": "A"}, "ingredients"), [item])

    def test_ing_prompt_harm(self):
        self.assertIn("Sezilarli xavf ma'lum emas", core.ING_PROMPT)

    def test_ing_prompt_uzbek_only(self):
        self.assertIn("FAQAT o'zbek tilida", core.ING_PROMPT)
        self.assertIn("ko'chirma", core.ING_PROMPT)

    def test_empty(self):
        self.assertEqual(core.summarize({"positive": [], "negative": []}), core.NOT_FOUND)


if __name__ == "__main__":
    unittest.main()
