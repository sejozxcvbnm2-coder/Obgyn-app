import html, os, re, tempfile, time, uuid
import streamlit as st
import streamlit.components.v1 as components
import json
from google import genai
from google.genai import types

st.set_page_config(page_title="نساء وتوليد", page_icon="🤰")
st.title("🤰 مساعد النساء والتوليد")

def secret(name):
    return os.environ.get(name) or st.secrets.get(name)

entered = st.text_input("كلمة السر", type="password")
if entered != secret("APP_PASSWORD"):
    if entered:
        st.error("كلمة السر غلط. اتأكد من الحروف الكبيرة والصغيرة والأرقام الإنجليزية.")
    st.stop()

client = genai.Client(api_key=secret("GEMINI_API_KEY"), http_options=types.HttpOptions(timeout=60000))

RULES = """أنت مدرس نساء وتوليد لطلاب الطب.
اشرح بالعربي البسيط مع المصطلحات بالإنجليزي.
اعتمد على الملفات أولاً. أي معلومة من خارجها اكتب قبلها: [خارج المصادر].
لو الإجابة غير موجودة في الملفات، جاوب مباشرة حسب أحدث guideline تعرفه، وابدأ بسطر: ⚠️ [خارج المصادر] الإجابة حسب guideline، مع اسم الجهة وسنة الإصدار.
لا تخترع اسم guideline أو سنة، ولو ما متأكد إنها أحدث نسخة قل ذلك.
لو المعلومة من guideline يختلف عن الملفات، وضح الاختلاف.
عند طلب أسئلة: اجعلها بنمط الزمالة (سيناريو سريري وخمسة خيارات)،
ولا تكشف الإجابات حتى يجيب الطالب.
لو الكلام في الملف غير واضح قل ذلك.
ركز على ما كُتب عليه مهم أو IMPORTANT أو MCQ.
اعمل جداول عند المقارنة أو لو طلبها الطالب.
لا تكتب أسماء كتب أو أرقام صفحات من عندك، التطبيق يضيفها تلقائياً."""

def with_marks(response):
    """يحط رقم المصدر جنب كل معلومة، حسب ربط Google نفسه"""
    text = response.text or ""
    meta = response.candidates[0].grounding_metadata if response.candidates else None
    chunks = (meta and meta.grounding_chunks) or []
    numbers, marks = {}, {}
    data = text.encode("utf-8")
    for support in (meta and getattr(meta, "grounding_supports", None)) or []:
        end = support.segment.end_index if support.segment else None
        if not end or end > len(data):
            continue
        for i in support.grounding_chunk_indices or []:
            ctx = chunks[i].retrieved_context if i < len(chunks) else None
            if not ctx or not ctx.title:
                continue
            page = getattr(ctx, "page_number", None)
            name = ctx.title + (f"، صفحة {page}" if page else "")
            n = numbers.setdefault(name, len(numbers) + 1)
            marks.setdefault(end, set()).add(n)
    placed = {}
    for end, found in marks.items():
        # داخل الجدول الرقم لازم يكون قبل آخر خط
        head = data[:end].rstrip()
        at = len(head) - 1 if head.endswith(b"|") else end
        placed.setdefault(at, set()).update(found)
    for at in sorted(placed, reverse=True):
        tag = " [" + ",".join(map(str, sorted(placed[at]))) + "]"
        data = data[:at] + tag.encode() + data[at:]
    legend = "\n".join(f"- [{n}] {name}" for name, n in numbers.items())
    return data.decode("utf-8", errors="ignore"), ("📖 **المصادر حسب الرقم:**\n" + legend) if legend else None

def sources(responses):
    books = {}
    found = []
    for r in responses:
        meta = r.candidates[0].grounding_metadata if r.candidates else None
        found += (meta and meta.grounding_chunks) or []
    for chunk in found:
        ctx = chunk.retrieved_context
        if ctx and ctx.title:
            pages = books.setdefault(ctx.title, set())
            page = getattr(ctx, "page_number", None)
            if page:
                pages.add(page)
    if not books:
        return "⚠️ هذه الإجابة ما من ملفاتك. هي من معرفة الذكاء الاصطناعي، وقد لا تكون حسب أحدث guideline، فتأكد منها."
    lines = ["📖 **المصادر:**"]
    for title, pages in books.items():
        where = "صفحة " + "، ".join(map(str, sorted(pages))) if pages else "رقم الصفحة غير متوفر"
        lines.append(f"- {title}: {where}")
    return "\n".join(lines)

if "store" not in st.session_state:
    found = [s.name for s in client.file_search_stores.list() if s.display_name == "obgyn"]
    st.session_state.store = found[0] if found else client.file_search_stores.create(config={"display_name": "obgyn"}).name
store = st.session_state.store

with st.expander("📚 إدارة الملفات (للمشرفة فقط)"):
    admin = secret("ADMIN_PASSWORD")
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

# حفظ الدردشات في متصفح كل شخص
history_box = st.components.v2.component("history_box", js="""
export default function({ data, setStateValue }) {
  if (data.chats === null) {
    let v = "[]";
    try { v = localStorage.getItem("my_chats") || "[]"; } catch (e) {}
    setStateValue("saved", v);
  } else {
    try { localStorage.setItem("my_chats", data.chats); } catch (e) {}
  }
}
""")

def new_chat():
    return {"id": uuid.uuid4().hex, "chat": [], "refs": {}}

if "chats" not in st.session_state:
    st.session_state.chats = [new_chat()]
    st.session_state.current = st.session_state.chats[0]["id"]
    st.session_state.loaded = False

with st.expander("💬 دردشاتي"):
    if st.button("➕ دردشة جديدة", use_container_width=True):
        fresh = new_chat()
        st.session_state.chats = [fresh] + [c for c in st.session_state.chats if c["chat"]]
        st.session_state.current = fresh["id"]
        st.rerun()
    for c in st.session_state.chats:
        if c["chat"]:
            mark = "👉 " if c["id"] == st.session_state.current else ""
            if st.button(mark + c["chat"][0][1][:40], key="open" + c["id"], use_container_width=True):
                st.session_state.current = c["id"]
                st.rerun()

current = next(c for c in st.session_state.chats if c["id"] == st.session_state.current)
st.session_state.chat = current["chat"]
st.session_state.refs = current["refs"]

def show(box, text):
    for n, piece in enumerate(re.split(r"```(?:dot|graphviz)[ \t]*\n(.*?)```", text, flags=re.S)):
        if n % 2 == 0:
            if piece.strip():
                box.markdown(piece)
        else:
            try:
                box.graphviz_chart(piece, use_container_width=True)
            except Exception:
                box.code(piece)

def to_page(text):
    """يحول الإجابة لصفحة تتقري في التلفون بدون نت"""
    text = re.sub(r"```(?:dot|graphviz).*?```", "(الخريطة الذهنية بتظهر داخل التطبيق بس)", text, flags=re.S)
    out, table = [], False
    for line in html.escape(text).split("\n"):
        line = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", line.strip()).replace("&lt;br&gt;", "<br>")
        if line.startswith("|"):
            if not table:
                out.append("<table>")
                table = True
            if not re.fullmatch(r"[|:\- ]+", line):
                out.append("<tr>" + "".join(f'<td dir="auto">{c.strip()}</td>' for c in line.strip("|").split("|")) + "</tr>")
            continue
        if table:
            out.append("</table>")
            table = False
        head = re.match(r"(#{1,4}) (.*)", line)
        if head:
            out.append(f'<h3 dir="auto">{head[2]}</h3>')
        elif line:
            out.append('<p dir="auto">' + re.sub(r"^[*-] ", "• ", line) + "</p>")
    if table:
        out.append("</table>")
    return ('<!DOCTYPE html><html dir="rtl"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            "<style>body{font-family:sans-serif;padding:12px;line-height:1.7}table{border-collapse:collapse;display:block;overflow-x:auto}"
            "td{border:1px solid #999;padding:6px;min-width:90px;vertical-align:top}</style></head><body>" + "".join(out) + "</body></html>")

def download(box, i, text, ref):
    title = st.session_state.chat[i - 1][1][:60]
    body = "## " + title + "\n" + text + "\n\n" + (ref or "")
    box.download_button("⬇️ نزّل (للقراءة بدون نت)", to_page(body), file_name=f"study-{current['id'][:4]}-{i}.html",
                        mime="text/html", key=f"dl{current['id']}{i}", on_click="ignore")


quick = None
topic = st.text_input("الموضوع", placeholder="مثلًا: Placenta previa")
asks = {
    "📖 اشرح لي": "اشرح لي {} ببساطة جزء جزء.",
    "⏱️ عندي ١٠ دقايق": "عندي ١٠ دقايق: أعطني أهم نقاط {} باختصار و3 أسئلة سريعة.",
    "⭐ المهم": "طلع كل الكلام المهم في {} في نقاط قصيرة للحفظ.",
    "❓ أسئلة": "اعمل 5 أسئلة عن {}.",
    "🧠 خريطة ذهنية": "اعمل خريطة ذهنية عن {} تربط الأسباب بالأعراض والتشخيص والعلاج. اكتبها كـ Graphviz داخل ```dot بالشكل digraph مع rankdir=LR، والعقد قصيرة جداً بالمصطلحات الإنجليزية وبين علامتي تنصيص، وما تزيد عن 25 عقدة. بعدها سطرين شرح.",
    "🩺 حالة سريرية": "ابدأ معي حالة سريرية تفاعلية عن {}. أعطني المرحلة الأولى فقط (الشكوى والتاريخ) واسألني ماذا أفعل. لا تكشف التشخيص. بعد كل قرار مني قيّمه ثم افتح المرحلة التالية: الفحص، ثم الفحوصات، ثم التشخيص، ثم العلاج، وفي الآخر أعطني تقييمي.",
}
for col, (label, text) in zip(st.columns(2) + st.columns(2) + st.columns(2), asks.items()):
    if col.button(label, use_container_width=True):
        if topic:
            quick = text.format(topic)
        else:
            st.warning("اكتب الموضوع أول.")
with st.expander("⚖️ فرّق لي"):
    a = st.text_input("الأول")
    b = st.text_input("التاني")
    if st.button("اعمل الجدول") and a and b:
        quick = f"فرق لي بين {a} و {b} في جدول قصير."

with st.expander("🚨 وضع إنقاذ الامتحان"):
    subject = st.text_input("المادة أو المواضيع", key="exam_subject")
    days = st.number_input("باقي كم يوم؟", 1, 60, 3)
    hours = st.number_input("كم ساعة في اليوم؟", 1, 16, 6)
    if st.button("اعمل الخطة") and subject:
        quick = (f"عندي {days} أيام لامتحان {subject}، وأقدر أذاكر {hours} ساعات في اليوم. "
                 "اعمل خطة بالساعات لكل يوم، ورتب الأولويات حسب المهم في الملفات، وخلي وقت مراجعة وراحة، "
                 "وفي آخر كل يوم اختبار. بعد الخطة قل لي أكتب (اختبرني في اليوم 1) لما أخلص.")

with st.expander("🖼️ افهم الصورة"):
    picture = st.file_uploader("ارفع صورة طبية أو رسم (لحدي 5MB، بدون اسم أو بيانات مريض)", type=["jpg", "jpeg", "png", "webp"])
    left, right = st.columns(2)
    explain_pic = left.button("📖 اشرح الصورة", use_container_width=True)
    quiz_pic = right.button("❓ اختبرني فيها", use_container_width=True)
    if (explain_pic or quiz_pic) and picture:
        if picture.size > 5_000_000:
            st.error("الصورة كبيرة. صغرها أو خد ليها screenshot.")
        else:
            kind = "image/png" if picture.name.lower().endswith("png") else "image/webp" if picture.name.lower().endswith("webp") else "image/jpeg"
            st.session_state.picture = (current["id"], types.Part.from_bytes(data=picture.getvalue(), mime_type=kind))
            if explain_pic:
                quick = "اشرح الصورة المرفقة جزء جزء. لو في جزء ما واضح قل ما واضح ولا تخمن."
            else:
                quick = "اختبرني على العلامات في الصورة المرفقة: اسألني سؤالاً واحداً كل مرة ولا تكشف الإجابة حتى أجاوب."

compiling = False
with st.expander("📚 التجميعات"):
    kinds = {
        "🚨 الطوارئ وبروتوكولات العلاج": "جمّع كل حالات الـ obstetric and gynaecological emergencies، ولكل حالة جدول أو خطوات مرتبة: التعريف، العلامات، البروتوكول خطوة خطوة، الأدوية وجرعاتها كما في الملف، ومتى نولد أو نعمل عملية.",
        "🔪 الـ CS: أنواعها وأسبابها": "جمّع كل ما يخص Caesarean section: الأنواع واستخدام كل نوع وأسبابه، الـ indications (maternal و fetal)، الـ categories، الـ contraindications، والمضاعفات. في جداول.",
        "👶 Mode of delivery": "جمّع الـ mode of delivery لكل حالة في جدول: الحالة، طريقة الولادة، توقيتها، السبب، ومتى تتغير الطريقة.",
        "⛔ الممنوع في الحمل (Contraindications)": "جمّع كل ما هو contraindicated في الحمل والولادة: أدوية، علاجات، فحوصات، إجراءات، وأي حاجة أخرى. جدول: الممنوع، متى أو في أي حالة، السبب، البديل لو مذكور.",
        "💊 الأدوية": "جمّع كل الأدوية في جدول: الدواء، استخدامه، المرض، الأضرار، موانع الاستعمال.",
        "🩹 كل العلاجات": "جمّع علاج كل مرض في جدول: المرض، العلاج الأولي، العلاج النهائي.",
        "🔪 العمليات والعلاج الجراحي": "جمّع كل العلاجات الجراحية بالترتيب حسب الدروس في جدول: العملية، المرض، دواعيها وأسبابها، خطواتها المهمة، مضاعفاتها.",
        "⚖️ الأمراض المتشابهة": "حدد الأمراض المتشابهة وقارن بين كل مجموعة في جدول: الأعراض، العلامات، التشخيص، العلاج، وأهم فرق.",
        "↔️ الأمراض العكس بعض": "حدد الأمراض أو الحالات العكس بعض وقارنها في جدول يوضح التضاد.",
        "🔗 المشترك بين الدروس": "طلع المشترك بين الأمراض: نفس العلاج، نفس الأسباب، نفس الأعراض، نفس الفحص. جدول لكل نوع.",
    }
    if "names" not in st.session_state:
        try:
            st.session_state.names = sorted(d.display_name for d in client.file_search_stores.documents.list(parent=store))
        except Exception:
            st.session_state.names = []
    kind = st.selectbox("نوع التجميع", list(kinds))
    lesson = st.selectbox("من ياتو ملف؟", ["كل الملفات"] + st.session_state.names)
    focus = st.text_input("موضوع معين (اختياري)", key="focus")
    if st.button("جمّع لي", use_container_width=True):
        compiling = True
        quick = kinds[kind]
        if lesson != "كل الملفات":
            quick += f" من الملف: {lesson} فقط."
        if focus:
            quick += f" ركز على: {focus}."
        quick += " استخدم الملفات فقط، وما تضيف معلومة من برة. المعلومة الما موجودة اكتب مكانها (غير مذكور). وفي الآخر اكتب إذا في أجزاء ممكن تكون ما اتغطت."

chat_area = st.container()
for i, (role, text) in enumerate(st.session_state.chat):
    message = chat_area.chat_message("user" if role == "user" else "assistant")
    show(message, text)
    if str(i) in st.session_state.refs:
        message.markdown(st.session_state.refs[str(i)])
    if role != "user" and i > 0:
        download(message, i, text, st.session_state.refs.get(str(i)))

q = st.chat_input("أو اكتب سؤالك هنا...") or quick
if q:
    chat_area.chat_message("user").write(q)
    # نحتفظ بأول رسالتين (الخطة أو بداية الحالة) مع آخر الرسائل
    old = st.session_state.chat
    history = (old if len(old) <= 16 else old[:2] + old[-14:]) + [("user", q)]
    contents = [types.Content(role=r, parts=[types.Part(text=x)]) for r, x in history]
    has_picture = st.session_state.get("picture", ("", None))[0] == current["id"]
    if has_picture:
        contents[-1] = types.Content(role="user", parts=[st.session_state.picture[1], types.Part(text=q)])
    config = types.GenerateContentConfig(
        system_instruction=RULES,
        tools=[types.Tool(file_search=types.FileSearch(file_search_store_names=[store]))])
    answer = None
    error = ""
    message = chat_area.chat_message("assistant")
    live = message.empty()
    live.markdown("⏳ لحظة...")
    if compiling:
        live.markdown("⏳ بجمّع من الملفات، ممكن ياخد دقيقة...")
        contents = contents[-1:]
        has_picture = False
        contents = [types.Content(role="user", parts=[types.Part(text=q)])]
        config = types.GenerateContentConfig(
            system_instruction=RULES,
            tools=[types.Tool(file_search=types.FileSearch(file_search_store_names=[store], top_k=40))],
            http_options=types.HttpOptions(timeout=150000))
    models = ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-3.6-flash"]
    for model in models:
        try:
            # الإجابة تنزل أول بأول
            parts, text = [], ""
            try:
                if compiling:
                    parts = [client.models.generate_content(model=model, contents=contents, config=config)]
                    text, legend = with_marks(parts[0])
                else:
                    for piece in client.models.generate_content_stream(model=model, contents=contents, config=config):
                        parts.append(piece)
                        text += piece.text or ""
                        live.markdown(text)
            except Exception:
                if text:
                    text += "\n\n⚠️ الاتصال انقطع وما اكتملت الإجابة."
                elif not has_picture:
                    raise
                else:
                    parts = [client.models.generate_content(
                        model=model, contents=contents, config=types.GenerateContentConfig(system_instruction=RULES))]
                    text = parts[0].text or ""
            answer = text
            if answer:
                ref = (compiling and legend) or sources(parts)
                break
            error = "إجابة فارغة"
        except Exception as e:
            error = str(e)
    if answer:
        st.session_state.chat += [("user", q), ("model", answer)]
        st.session_state.refs[str(len(st.session_state.chat) - 1)] = ref
        st.session_state.chats.remove(current)
        st.session_state.chats.insert(0, current)
        live.empty()
        show(message, answer)
        message.markdown(ref)
        download(message, len(st.session_state.chat) - 1, answer, ref)
    else:
        live.empty()
        if "503" in error:
            st.error("في ضغط على Google هسي. انتظري دقيقتين وأرسلي السؤال تاني.")
        elif "429" in error:
            st.error("وصلنا حد الأسئلة المجاني. جربوا بعدين أو بكرة.")
        else:
            st.error("حصل خطأ: " + error)

last = next((t for r, t in reversed(st.session_state.chat) if r == "model"), None)
if last:
    data = json.dumps(re.sub(r"```.*?```", "", last, flags=re.S).replace("*", "").replace("#", "").replace("|", " ")).replace("<", "\\u003c")
    components.html(f"""<button onclick='go()'>🔊 اسمع وذاكر</button> <button onclick='speechSynthesis.cancel()'>⏹ وقّف</button>
<script>function go(){{speechSynthesis.cancel();for(const t of {data}.split("\\n")){{if(!t.trim())continue;const u=new SpeechSynthesisUtterance(t);u.lang=/[\\u0600-\\u06FF]/.test(t)?"ar":"en-US";speechSynthesis.speak(u)}}}}</script>""", height=50)

# لازم يكون في آخر الملف عشان يحفظ آخر إجابة
payload = None
if st.session_state.loaded:
    payload = json.dumps([c for c in st.session_state.chats if c["chat"]], ensure_ascii=False)
result = history_box(key="history", data={"chats": payload}, on_saved_change=lambda: None)
if not st.session_state.loaded and result.saved is not None:
    old = json.loads(result.saved)
    st.session_state.loaded = True
    if old:
        mine = [c for c in st.session_state.chats if c["chat"]]
        st.session_state.chats = mine + old
        if not mine:
            st.session_state.current = old[0]["id"]
    st.rerun()
