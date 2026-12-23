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
                        text = '{"cosmetic": true}' if "kosmetika" in k["contents"] else "not json"
                    return R()
        r = core.analyze("X", Bad(), G())
        self.assertEqual(len(r["errors"]), 3)
        self.assertNotIn("SECRET123", " ".join(r["errors"]))
        self.assertIn("Tavily", r["errors"][0])
        class Ok:
            def search(self, *a, **k):
                return {"results": [{"url": "http://a", "title": "Xcream", "content": "text"}]}
        r = core.analyze("Xcream", Ok(), G())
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

    # 1) kosmetika tekshiruvi
    def test_not_cosmetic_stops(self):
        calls = []
        class G:
            class models:
                @staticmethod
                def generate_content(**k):
                    calls.append(k["contents"])
                    class R:
                        text = '{"cosmetic": false}'
                    return R()
        class T_:
            def search(self, *a, **k):
                raise AssertionError("qidiruv bo'lmasligi kerak")
        r = core.analyze("iPhone 15", T_(), G())
        self.assertTrue(r["not_cosmetic"])
        self.assertEqual((r["ingredients"], r["prices"], r["errors"]), ([], [], []))
        self.assertEqual(len(calls), 1)

    # 2) manba filtri
    def test_relevance(self):
        p = "CeraVe Foaming Cleanser"
        self.assertTrue(core.relevant(p, "CeraVe Foaming Facial Cleanser", "https://x/a", "", 0.75, False))
        self.assertTrue(core.relevant(p, "", "https://incidecoder.com/products/cerave-foaming-cleanser", "", 0.75, False))
        self.assertFalse(core.relevant(p, "Foaming Cleanser guide", "https://x/a", "", 0.75, False))  # brend yo'q
        self.assertFalse(core.relevant(p, "CeraVe moisturizer", "https://x/a", "", 0.75, False))  # 1/3 emas, 1/3
        self.assertFalse(core.relevant(p, "CeraVe", "https://x/a", "foaming cleanser", 0.75, False))  # matn hisobga olinmaydi
        self.assertTrue(core.relevant(p, "CeraVe", "https://x/a", "foaming cleanser", 0.6, True))  # sharh/narx: matn
        self.assertFalse(core.relevant("iPhone 15", "Samsung S24", "https://x", "iphone 15 yo'q", 0.6, False))

    def test_collect_drops_irrelevant(self):
        class Tv:
            def search(self, *a, **k):
                return {"results": [{"url": "http://ok/cerave-foaming-cleanser", "title": "CeraVe Foaming Cleanser", "content": "x"},
                                    {"url": "http://bad/page", "title": "Other", "content": "y"}]}
        s, e, d = core.collect(Tv(), "CeraVe Foaming Cleanser", [("q", None, None)], 0.75, False)
        self.assertEqual(list(s), ["http://ok/cerave-foaming-cleanser"])
        self.assertEqual(d, 1)

    # 3) bitta manba
    def test_best_source(self):
        rows = [{"name": "a", "source_url": "u1"}, {"name": "b", "source_url": "u2"}, {"name": "c", "source_url": "u2"}]
        self.assertEqual([r["name"] for r in core.best_source(rows)], ["b", "c"])

    # 4) "150 ming so'm"
    def test_ming_price(self):
        src = {"http://a": "Narxi 150 ming so'm"}
        it = {"price": 150000, "currency": "UZS", "quote": "Narxi 150 ming so'm", "source_url": "http://a"}
        self.assertEqual(core.verify_prices([it], src)[0]["price"], 150000)
        self.assertEqual(core.verify_prices([dict(it, price=15000)], src), [])  # 15 ming emas
        self.assertEqual(core.verify_prices([dict(it, price=150)], src), [])

    # 5) AI xulosa
    def test_ai_summary(self):
        rv = {"positive": [{"text": "Menga yoqdi"}], "negative": []}
        class G:
            class models:
                @staticmethod
                def generate_content(**k):
                    class R:
                        text = "Xaridorlar mahsulotni yoqtirgan."
                    assert "Menga yoqdi" in k["contents"]
                    return R()
        self.assertEqual(core.ai_summary(G(), "m", rv), ("Xaridorlar mahsulotni yoqtirgan.", True))
        class Bad:
            class models:
                @staticmethod
                def generate_content(**k):
                    raise ValueError("boom")
        txt, ai = core.ai_summary(Bad(), "m", rv)
        self.assertFalse(ai)
        self.assertIn("1 ta ijobiy", txt)
        self.assertEqual(core.ai_summary(G(), "m", {"positive": [], "negative": []}), (core.NOT_FOUND, False))

    def test_empty(self):
        self.assertEqual(core.summarize({"positive": [], "negative": []}), core.NOT_FOUND)


if __name__ == "__main__":
    unittest.main()
