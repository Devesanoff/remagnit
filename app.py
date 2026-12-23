import streamlit as st
from PIL import Image

import core

st.set_page_config(page_title="ReMagnit", page_icon="🧴")
st.title("ReMagnit — skincare skaneri")

try:
    gkey, tkey = st.secrets["GEMINI_API_KEY"], st.secrets["TAVILY_API_KEY"]
except Exception:
    gkey = tkey = ""
if not gkey or not tkey:
    st.error("GEMINI_API_KEY va TAVILY_API_KEY secrets'da kiritilmagan.")
    st.stop()
model = st.secrets.get("GEMINI_MODEL", core.DEFAULT_MODEL)


@st.cache_resource
def clients(g, t):
    from google import genai
    from tavily import TavilyClient
    return genai.Client(api_key=g), TavilyClient(api_key=t)


gemini, tavily = clients(gkey, tkey)

name = st.text_input("Mahsulot nomi", placeholder="CeraVe Foaming Cleanser")
img = st.file_uploader("yoki rasm/skrinshot", type=["png", "jpg", "jpeg", "webp"])

if st.button("Tekshirish", type="primary"):
    product = name.strip()
    if not product and img:
        with st.spinner("Rasmdan nom o'qilmoqda..."):
            try:
                product = core.product_from_image(gemini, model, Image.open(img))
            except Exception as e:
                st.error(f"Rasmni o'qib bo'lmadi: {type(e).__name__}")
        if product:
            st.info(f"Rasmdan o'qilgan nom: {product}")
    if not product:
        st.warning("Mahsulot nomini yozing yoki rasm yuklang.")
        st.stop()
    with st.spinner("Qidirilmoqda..."):
        try:
            res = core.analyze(product, tavily, gemini, model)
        except Exception as e:
            st.error(f"Xatolik: {type(e).__name__}: {e}")
            st.stop()

    if res["not_cosmetic"]:
        st.warning("Bu skincare/makeup mahsuloti emas.")
        st.stop()
    for e in res["errors"]:
        st.error(e)
    with st.expander("Jurnal"):
        st.write("\n\n".join(res["log"]) or "-")

    st.header("1. Tarkib")
    if not res["ingredients"]:
        st.write(core.NOT_FOUND)
    for i in res["ingredients"]:
        st.markdown(f"**{i['name']}** — vazifasi: {i['function']}; foydasi: {i['benefit']}; "
                    f"zarari: {i['harm']} _(AI tahlili)_ · [manba]({i['source_url']})")

    st.header("2. Sharhlar")
    for kind, title in (("positive", "Ijobiy"), ("negative", "Salbiy")):
        st.subheader(title)
        if not res["reviews"][kind]:
            st.write(core.NOT_FOUND)
        for r in res["reviews"][kind]:
            st.markdown(f"> {r['text']}\n\n🇺🇿 {r['translation'] or core.NOT_FOUND} _(AI tarjimasi)_\n\n— {r['author']} · [manba]({r['source_url']})")
    st.write(f"**{'AI xulosasi' if res['summary_ai'] else 'Xulosa'}:** {res['summary']}")

    st.header("3. Narxlar")
    for g in core.PRICE_GROUPS:
        st.subheader(g)
        rows = [p for p in res["prices"] if core.price_group(p["source_url"]) == g]
        if not rows:
            st.write(core.NOT_FOUND)
        for n, p in enumerate(rows):
            tag = "**Eng arzon:** " if n == 0 else ""
            st.markdown(f"{tag}{p['price']:,} so'm — {p['seller']} · [havola]({p['source_url']})")
