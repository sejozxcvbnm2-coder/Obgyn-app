import os, tempfile, time
import streamlit as st
from google import genai
from google.genai import types

st.set_page_config(page_title="نساء وتوليد", page_icon="🤰")
st.title("🤰 مساعد النساء والتوليد")

if st.text_input("كلمة السر", type="password") != st.secrets["APP_PASSWORD"]:
    st.stop()

client = genai.Client(api_key=st.secrets["GEMINI_API_KEY"])

RULES = """أنت مدرس نساء وتوليد لطلاب الطب.
اشرح بالعربي البسيط مع المصطلحات بالإنجليزي.
اعتمد على الملفات أولاً. أي معلومة من خارجها اكتب قبلها: [خارج المصادر].
عند طلب أسئلة: اجعلها بنمط الزمالة (سيناريو سريري وخمسة خيارات)،
ولا تكشف الإجابات حتى يجيب الطالب.
لا تكتب أسماء كتب أو أرقام صفحات من عندك، التطبيق يضيفها تلقائياً."""

def sources(response):
    books = {}
    meta = response.candidates[0].grounding_metadata
    for chunk in (meta and meta.grounding_chunks) or []:
        ctx = chunk.retrieved_context
        if ctx and ctx.title:
            pages = books.setdefault(ctx.title, set())
            page = getattr(ctx, "page_number", None)
            if page:
                pages.add(page)
    if not books:
        return "⚠️ لا يوجد مصدر من الكتب لهذه الإجابة."
    lines = ["📖 **المصادر:**"]
    for title, pages in books.items():
        where = "صفحة " + "، ".join(map(str, sorted(pages))) if pages else "رقم الصفحة غير متوفر"
        lines.append(f"- {title}: {where}")
    return "\n".join(lines)

if "store" not in st.session_state:
    found = [s.name for s in client.file_search_stores.list() if s.display_name == "obgyn"]
    st.session_state.store = found[0] if found else client.file_search_stores.create(config={"display_name": "obgyn"}).name
    st.session_state.chat = []
store = st.session_state.store

with st.expander("📚 إدارة الملفات (للمشرفة فقط)"):
    admin = st.secrets.get("ADMIN_PASSWORD")
    if admin and st.text_input("كلمة سر المشرفة", type="password") == admin:
        files = st.file_uploader("اختاري الملفات", type=["pdf", "docx", "pptx", "txt"], accept_multiple_files=True)
        if st.button("رفع") and files:
            for f in files:
                with st.spinner("جاري رفع " + f.name):
                    with tempfile.NamedTemporaryFile(delete=False, suffix=os.path.splitext(f.name)[1]) as t:
                        t.write(f.getvalue())
                    op = client.file_search_stores.upload_to_file_search_store(
                        file=t.name, file_search_store_name=store, config={"display_name": f.name})
                    while not op.done:
                        time.sleep(5)
                        op = client.operations.get(op)
                    os.remove(t.name)
                st.success("تم رفع " + f.name)

        st.subheader("الملفات المحفوظة")
        for d in client.file_search_stores.documents.list(parent=store):
            st.write("• " + d.display_name)
            if st.button("🗑️ حذف", key=d.name):
                client.file_search_stores.documents.delete(name=d.name, config={"force": True})
                st.rerun()

if "refs" not in st.session_state:
    st.session_state.refs = {}

for i, (role, text) in enumerate(st.session_state.chat):
    message = st.chat_message("user" if role == "user" else "assistant")
    message.write(text)
    if i in st.session_state.refs:
        message.markdown(st.session_state.refs[i])

q = st.chat_input("اسألي، أو قولي: اعملي أسئلة عن...")
if q:
    st.chat_message("user").write(q)
    history = st.session_state.chat[-8:] + [("user", q)]
    contents = [types.Content(role=r, parts=[types.Part(text=x)]) for r, x in history]
    config = types.GenerateContentConfig(
        system_instruction=RULES,
        tools=[types.Tool(file_search=types.FileSearch(file_search_store_names=[store]))])
    answer = None
    error = ""
    with st.spinner("لحظة..."):
        models = ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite"]
        for attempt, model in enumerate(models * 2):
            if attempt == len(models):
                time.sleep(10)
            try:
                response = client.models.generate_content(model=model, contents=contents, config=config)
                answer = response.text
                if answer:
                    ref = sources(response)
                    break
                error = "إجابة فارغة"
            except Exception as e:
                error = str(e)
    if answer:
        st.session_state.chat += [("user", q), ("model", answer)]
        st.session_state.refs[len(st.session_state.chat) - 1] = ref
        message = st.chat_message("assistant")
        message.write(answer)
        message.markdown(ref)
    else:
        if "503" in error:
            st.error("في ضغط على Google هسي. انتظري دقيقتين وأرسلي السؤال تاني.")
        elif "429" in error:
            st.error("وصلنا حد الأسئلة المجاني. جربوا بعدين أو بكرة.")
        else:
            st.error("حصل خطأ: " + error)
