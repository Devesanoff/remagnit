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
    out = []
    for it in items or []:
        text = _src(sources, it.get("source_url"))
        name = it.get("name", "")
        if not text or not norm(name) or norm(name) not in norm(text):
            continue
        row = {"name": name, "source_url": it["source_url"]}
        for f in ("function", "benefit", "harm"):
            d = it.get(f) or {}
            ok = isinstance(d, dict) and d.get("text") and quote_in_source(d.get("quote"), text)
            row[f] = d["text"] if ok else NOT_FOUND
        out.append(row)
    return out


def verify_reviews(items, sources):
    out = {"positive": [], "negative": []}
    for it in items or []:
        text = _src(sources, it.get("source_url"))
        kind = it.get("sentiment")
        if not text or kind not in out or not quote_in_source(it.get("quote"), text):
            continue
        author = it.get("author") or ""
        if not author or norm(author) not in norm(text):
            author = NOT_FOUND
        if len(out[kind]) < 3:
            out[kind].append({"text": it["quote"], "author": author, "source_url": it["source_url"]})
    return out


def verify_prices(items, sources):
    out = []
    for it in items or []:
        text = _src(sources, it.get("source_url"))
        q = it.get("quote")
        if not text or not quote_in_source(q, text) or not price_in_quote(it.get("price"), q):
            continue
        if str(it.get("currency", "")).upper() not in ("UZS", "SO'M", "SOM", "СУМ"):
            continue
        out.append({"price": int(digits(str(it["price"]))), "seller": it.get("seller") or NOT_FOUND,
                    "channel": it.get("channel") or "", "source_url": it["source_url"]})
    out.sort(key=lambda r: r["price"])
    return out


PROMPT = """Mahsulot: {product}
Quyida manba matnlari (URL bilan). FAQAT shu matnlardan foydalan, o'zingdan hech narsa qo'shma.
Har bir element uchun source_url va matndan AYNAN ko'chirilgan quote (200 belgidan qisqa, "..." siz) ber.
JSON qaytar:
{{"ingredients":[{{"name":"","source_url":"",
  "function":{{"text":"","quote":""}},"benefit":{{"text":"","quote":""}},"harm":{{"text":"","quote":""}}}}],
 "reviews":[{{"sentiment":"positive|negative","quote":"","author":"","source_url":""}}],
 "prices":[{{"price":0,"currency":"UZS","seller":"","channel":"telegram|instagram|uzum|shop","quote":"","source_url":""}}]}}
Matnda yo'q narsa uchun element qo'shma. Ingredient function/benefit/harm matnda aytilmagan bo'lsa text va quote ni bo'sh qoldir.

MANBALAR:
{docs}"""


def collect_sources(tavily, product):
    queries = [
        f"{product} ingredients INCI list",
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
