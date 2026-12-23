"""ReMagnit core: qidiruv, Gemini orqali ajratish va manba matnida tekshirish.

Qoida: hech narsa to'qilmaydi. Har bir element manba matnidan aynan olingan
iqtibos (quote) bilan keladi va kodda tekshiriladi. Tekshiruvdan o'tmasa tashlanadi.
"""
import json
import logging
import re
import unicodedata

log = logging.getLogger("remagnit")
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


_RULES = """Faqat quyidagi manba matnlaridan foydalan, o'zingdan hech narsa qo'shma.
quote - matndan AYNAN ko'chirilgan (200 belgidan qisqa, "..." siz). Matnda yo'q narsa uchun element qo'shma.
Faqat JSON qaytar."""

ING_PROMPT = """Mahsulot: {product}
""" + _RULES + """
Vazifa: manbadagi TO'LIQ INCI ro'yxati (incidecoder.com yoki rasmiy sayt), barcha ingredient, manbadagi tartibda,
nomi matndan aynan ko'chirilgan. function/benefit/harm - FAQAT o'zbek tilida, oddiy xaridor tushunadigan 1 gap, o'z so'zing bilan yoz;
manbadagi inglizcha gapni ko'chirma. Faqat name asl holida (INCI) qoladi. HAR BIR ingredient uchun to'ldir.
harm: aniq yoz (masalan, "sezgir terini qichitishi mumkin", "ko'zga tushsa achishtiradi"); xavfi past bo'lsa
aynan "Sezilarli xavf ma'lum emas" deb yoz. function va benefit ham bo'sh qolmasin.
{{"ingredients":[{{"name":"","source_url":"","function":"","benefit":"","harm":""}}]}}

MANBALAR:
{docs}"""

REV_PROMPT = """Mahsulot: {product}
""" + _RULES + """
Vazifa: FAQAT xaridorning shaxsiy fikri (birinchi shaxsda tajriba). Brend sayti, do'kon/sotuvchi tavsifi, reklama,
maqola - KIRITMA. translation_uz - quote ning o'zbekcha tarjimasi.
{{"reviews":[{{"sentiment":"positive|negative","is_customer":true,"quote":"","translation_uz":"","author":"","source_url":""}}]}}

MANBALAR:
{docs}"""

PRICE_PROMPT = """Mahsulot: {product}
""" + _RULES + """
Vazifa: shu mahsulotning narxlari.
{{"prices":[{{"price":0,"currency":"UZS","seller":"","channel":"telegram|instagram|uzum|shop","quote":"","source_url":""}}]}}

MANBALAR:
{docs}"""

SOCIAL = ["t.me", "instagram.com", "uzum.uz"]
ING_QUERIES = ["{p} ingredients INCI list incidecoder"]
REV_QUERIES = ["{p} customer review reddit makeupalley", "{p} review pros cons"]
# (so'rov, include_domains, exclude_domains)
PRICE_SEARCHES = [("{p} narxi", ["t.me"], None), ("{p} narxi", ["instagram.com"], None),
                  ("{p} narxi", ["uzum.uz"], None), ("{p} narxi цена so'm", None, SOCIAL)]


class StageError(Exception):
    pass


def scrub(msg):
    msg = re.sub(r"AIza[\w-]+|tvly-[\w-]+", "***", str(msg))
    return msg[:300]


def collect(tavily, product, searches):
    """searches: [(query, include, exclude)]. Xato yashirilmaydi: hamma so'rov yiqilsa StageError."""
    sources, errors = {}, []
    for q, inc, exc in searches:
        kw = {"max_results": 6, "include_raw_content": True}
        if inc:
            kw["include_domains"] = inc
        if exc:
            kw["exclude_domains"] = exc
        try:
            r = tavily.search(q.format(p=product), **kw)
        except Exception as e:
            errors.append(f"{type(e).__name__}: {scrub(e)}")
            continue
        for x in r.get("results", []):
            t = x.get("raw_content") or x.get("content") or ""
            if t and x.get("url"):
                sources.setdefault(x["url"], t[:12000])
    if errors and len(errors) == len(searches):
        raise StageError("Tavily xatosi: " + " | ".join(errors))
    return sources, errors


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


def ask(gemini, model, prompt_t, product, sources, key):
    docs = "\n\n".join(f"URL: {u}\n{t}" for u, t in sources.items())
    try:
        r = generate(gemini, model, prompt_t.format(product=product, docs=docs),
                     config={"response_mime_type": "application/json", "temperature": 0})
    except Exception as e:
        raise StageError(f"Gemini xatosi: {type(e).__name__}: {scrub(e)}")
    try:
        data = json.loads(r.text)
        items = data if isinstance(data, list) else data[key]
        if not isinstance(items, list):
            raise ValueError("ro'yxat emas")
        return items
    except Exception as e:
        raise StageError(f"Gemini javobi JSON bo'lib o'qilmadi ({type(e).__name__}): {scrub((r.text or '')[:120])}")


def summarize(reviews):
    p, n = len(reviews["positive"]), len(reviews["negative"])
    if not p and not n:
        return NOT_FOUND
    return f"Tekshirilgan sharhlar: {p} ta ijobiy, {n} ta salbiy."


def _stage(name, res, empty, searches, tavily, gemini, model, product, prompt_t, key, verify, count):
    msgs = res.setdefault("log", [])
    try:
        sources, serr = collect(tavily, product, searches)
        for e in serr:
            res["errors"].append(f"[{name}] {e}")
        msgs.append(f"[{name}] manbalar: {len(sources)}")
        log.info("[%s] manbalar: %d", name, len(sources))
        if not sources:
            return empty
        items = ask(gemini, model, prompt_t, product, sources, key)
        out = verify(items, sources)
        dropped = len(items) - count(out)
        msgs.append(f"[{name}] Gemini: {len(items)}, tekshiruvdan o'tmadi: {dropped}")
        log.info("[%s] Gemini: %d, o'tmadi: %d", name, len(items), dropped)
        return out
    except StageError as e:
        res["errors"].append(f"[{name}] {e}")
        log.error("[%s] %s", name, e)
        return empty


def analyze(product, tavily, gemini, model=DEFAULT_MODEL):
    res = {"errors": [], "log": []}
    args = (tavily, gemini, model, product)
    res["ingredients"] = _stage("tarkib", res, [], [(q, None, None) for q in ING_QUERIES], *args,
                                ING_PROMPT, "ingredients", verify_ingredients, len)
    res["reviews"] = _stage("sharh", res, {"positive": [], "negative": []}, [(q, None, None) for q in REV_QUERIES],
                            *args, REV_PROMPT, "reviews", verify_reviews,
                            lambda o: len(o["positive"]) + len(o["negative"]))
    res["summary"] = summarize(res["reviews"])
    res["prices"] = _stage("narx", res, [], PRICE_SEARCHES, *args, PRICE_PROMPT, "prices", verify_prices, len)
    return res


def product_from_image(gemini, model, image):
    r = generate(gemini, model, contents=[image, "Faqat shu mahsulotning brendi va to'liq nomini bir qatorda yoz. Ko'rinmasa bo'sh qoldir."])
    return (r.text or "").strip()
