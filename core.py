"""ReMagnit core: qidiruv, Gemini orqali ajratish va manba matnida tekshirish.

Qoida: hech narsa to'qilmaydi. Har bir element manba matnidan aynan olingan
iqtibos (quote) bilan keladi va kodda tekshiriladi. Tekshiruvdan o'tmasa tashlanadi.
"""
import json
import re
import unicodedata

NOT_FOUND = "topilmadi"
DEFAULT_MODEL = "gemini-2.5-flash"
FALLBACK_MODELS = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-2.5-flash-lite"]
RETRIES = 2
MIN_PRICE = 10000


def norm(s):
    s = unicodedata.normalize("NFKC", s or "").lower()
    for a in "‘’ʼ`´′":
        s = s.replace(a, "'")
    for a in "“”«»":
        s = s.replace(a, '"')
    return re.sub(r"\s+", " ", s).strip()


def quote_in_source(quote, text):
    q = norm(quote)
    return len(q) >= 8 and q in norm(text)


def digits(s):
    return re.sub(r"\D", "", s or "")


def price_in_quote(price, quote):
    """Narx raqamlari iqtibos ichida bo'lishi shart (bo'shliq/nuqta ajratgichlar e'tiborsiz)."""
    p = digits(str(price))
    if not p:
        return False
    for m in re.finditer(r"\d[\d\s., ]*\d|\d", quote or ""):
        if digits(m.group()) == p:
            return True
    return False


def _src(sources, url):
    return sources.get(url)


def verify_ingredients(items, sources):
    """Faqat ingredient NOMI manba matnida borligi tekshiriladi. Vazifa/foyda/zarar - AI tahlili."""
    out, seen = [], set()
    for it in items or []:
        text = _src(sources, it.get("source_url"))
        name = (it.get("name") or "").strip()
        k = norm(name)
        if not text or not k or k in seen or k not in norm(text):
            continue
        seen.add(k)
        row = {"name": name, "source_url": it["source_url"]}
        for f in ("function", "benefit", "harm"):
            row[f] = (it.get(f) or "").strip() or NOT_FOUND
        out.append(row)
    return out


def verify_reviews(items, sources):
    out = {"positive": [], "negative": []}
    for it in items or []:
        text = _src(sources, it.get("source_url"))
        kind = it.get("sentiment")
        if not text or kind not in out or not quote_in_source(it.get("quote"), text):
            continue
        if it.get("is_customer") is not True:
            continue
        author = it.get("author") or ""
        if not author or norm(author) not in norm(text):
            author = NOT_FOUND
        if len(out[kind]) < 3:
            out[kind].append({"text": it["quote"], "translation": (it.get("translation_uz") or "").strip(),
                                  "author": author, "source_url": it["source_url"]})
    return out


def price_group(url):
    from urllib.parse import urlparse
    h = (urlparse(url or "").hostname or "").lower()
    d = lambda x: h == x or h.endswith("." + x)
    if d("t.me") or d("telegram.me"):
        return "Telegram"
    if d("instagram.com"):
        return "Instagram"
    if d("uzum.uz"):
        return "Uzum Market"
    return "Internet-do'konlar"


PRICE_GROUPS = ["Telegram", "Instagram", "Uzum Market", "Internet-do'konlar"]


def verify_prices(items, sources):
    out = []
    for it in items or []:
        text = _src(sources, it.get("source_url"))
        q = it.get("quote")
        if not text or not quote_in_source(q, text) or not price_in_quote(it.get("price"), q):
            continue
        if str(it.get("currency", "")).upper() not in ("UZS", "SO'M", "SOM", "СУМ"):
            continue
        if int(digits(str(it["price"]))) < MIN_PRICE:
            continue
        out.append({"price": int(digits(str(it["price"]))), "seller": it.get("seller") or NOT_FOUND,
                    "channel": it.get("channel") or "", "source_url": it["source_url"]})
    out.sort(key=lambda r: r["price"])
    return out


PROMPT = """Mahsulot: {product}
Quyida manba matnlari (URL bilan). Faqat shu matnlardan foydalan.
1) ingredients: manbadagi TO'LIQ INCI ro'yxati (incidecoder.com yoki rasmiy sayt), barcha ingredient, manbadagi tartibda,
   nomi matndan aynan ko'chirilgan. function/benefit/harm - o'zbek tilida sodda 1 gap (umumiy bilimingdan), bilmasang bo'sh qoldir.
2) reviews: FAQAT xaridorning shaxsiy fikri (birinchi shaxsda tajriba). Brend sayti, do'kon/sotuvchi tavsifi, reklama,
   maqola matni - KIRITMA (is_customer=false yoki qo'shma). quote matndan AYNAN ko'chirilgan (200 belgidan qisqa, "..." siz).
   translation_uz - quote ning o'zbekcha tarjimasi.
3) prices: har biri uchun source_url va matndan aynan quote.
JSON qaytar:
{{"ingredients":[{{"name":"","source_url":"","function":"","benefit":"","harm":""}}],
 "reviews":[{{"sentiment":"positive|negative","is_customer":true,"quote":"","translation_uz":"","author":"","source_url":""}}],
 "prices":[{{"price":0,"currency":"UZS","seller":"","channel":"telegram|instagram|uzum|shop","quote":"","source_url":""}}]}}
Matnda yo'q narsa uchun element qo'shma.

MANBALAR:
{docs}"""


def collect_sources(tavily, product):
    queries = [
        f"{product} ingredients INCI list incidecoder",
        f"{product} customer review reddit makeupalley",
        f"{product} review pros cons",
        f"{product} narxi цена so'm uzum.uz",
        f"{product} narxi t.me telegram instagram",
    ]
    sources = {}
    for q in queries:
        try:
            r = tavily.search(q, max_results=6, include_raw_content=True)
        except Exception:
            continue
        for x in r.get("results", []):
            t = x.get("raw_content") or x.get("content") or ""
            if t and x.get("url"):
                sources.setdefault(x["url"], t[:12000])
    return sources


def _retryable(e):
    c = getattr(e, "code", None) or getattr(e, "status_code", None)
    t = str(e)
    return c in (429, 503) or "503" in t or "429" in t or "UNAVAILABLE" in t or "RESOURCE_EXHAUSTED" in t


def generate(gemini, model, contents, config=None):
    """Birinchi model (secrets), keyin zaxira modellar. 503/429 da har modelga 2 marta qayta urinadi."""
    import time
    models = [model] + [m for m in FALLBACK_MODELS if m != model]
    last = None
    for m in models:
        for attempt in range(RETRIES + 1):
            try:
                return gemini.models.generate_content(model=m, contents=contents, config=config)
            except Exception as e:
                last = e
                if not _retryable(e):
                    raise
                if attempt < RETRIES:
                    time.sleep(1 + attempt)
    raise last


def extract(gemini, model, product, sources):
    docs = "\n\n".join(f"URL: {u}\n{t}" for u, t in sources.items())
    r = generate(
        gemini, model, PROMPT.format(product=product, docs=docs),
        config={"response_mime_type": "application/json", "temperature": 0})
    try:
        return json.loads(r.text)
    except Exception:
        return {}


def summarize(reviews):
    p, n = len(reviews["positive"]), len(reviews["negative"])
    if not p and not n:
        return NOT_FOUND
    return f"Tekshirilgan sharhlar: {p} ta ijobiy, {n} ta salbiy."


def analyze(product, tavily, gemini, model=DEFAULT_MODEL):
    sources = collect_sources(tavily, product)
    if not sources:
        return {"ingredients": [], "reviews": {"positive": [], "negative": []},
                "summary": NOT_FOUND, "prices": []}
    data = extract(gemini, model, product, sources)
    reviews = verify_reviews(data.get("reviews"), sources)
    return {"ingredients": verify_ingredients(data.get("ingredients"), sources),
            "reviews": reviews, "summary": summarize(reviews),
            "prices": verify_prices(data.get("prices"), sources)}


def product_from_image(gemini, model, image):
    r = generate(
        gemini, model, contents=[image, "Faqat shu mahsulotning brendi va to'liq nomini bir qatorda yoz. Ko'rinmasa bo'sh qoldir."])
    return (r.text or "").strip()
