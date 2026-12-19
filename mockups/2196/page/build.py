"""Builds the #2196 confirmation page from the mock-up images. Usage: python build.py"""
import html
import shutil
from pathlib import Path

HERE = Path(__file__).parent
SRC = HERE.parent / "m2196"
IMG = HERE / "img"

GROUPS = [
    ("قبل حفظ الرابط", [
        ("01-no-link", "لا رابط محفوظ", "الخانة فارغة وزر Save معطّل. تحتها خطوات «Publish to web» بالترتيب، ومنها أن تترك خانة «Automatically republish» مفعّلة."),
        ("02-pasted", "لصقت الرابط", "يصبح زر Save متاحًا."),
        ("03-checking", "جاري الفحص", "يقرأ الكارت الرابط بلا تسجيل دخول، تمامًا كما تقرؤه الإضافة."),
    ]),
    ("الرابط سليم", [
        ("04-saved", "حُفظ", "الرابط أجاب 200، وأول صف هو رأس RATE_KEY، وفيه أحدث صف كتبه الكارت، وعدد صفوفه يساوي التاريخ كله. يتحول الزر إلى Copy."),
        ("05-copied", "نُسخ", "كلمة «Copied» تظهر على الزر فقط، ولا تمسح سطر النتيجة."),
        ("05b-copy-failed", "تعذّر النسخ", "يقول الزر «Press Ctrl+C»، ويُحدَّد الرابط لتنسخه بنفسك."),
    ]),
    ("رفض عند الحفظ — لا يُحفظ الرابط", [
        ("06-refused", "Google رفض", "يذكر رقم الرد كما جاء (هنا 404) وخطوة واحدة، ولا يخمّن السبب."),
        ("07-not-a-publish-link", "ليس رابط نشر", "رابط التحرير /edit أو أي رابط لا يبدأ بـ /spreadsheets/d/e/ ولا يحمل output=tsv."),
        ("08-not-the-header", "أول صف ليس الرأس", "مثلًا نشرت شيتًا آخر، أو اخترت صيغة غير TSV."),
        ("08b-too-few-rows", "تبويب خطأ", "رابط T_EXCHANGE_RATES_LATEST: له نفس الرأس وفيه أحدث يوم، لكن صفوفه أقل من التاريخ (269 مقابل 538). يُرفض ابتداءً من ثاني كتابة؛ في اليوم الأول يتطابق التبويبان."),
        ("09-unreachable", "تعذّر الوصول لـ Google", "انقطاع الإنترنت مثلًا. احفظ مرة أخرى بعد عودته."),
    ]),
    ("بعد الحفظ — فحص كل ساعة", [
        ("10-behind", "Google لم يُعِد النشر بعد", "رمادي، ليس خطأ: Google يحتاج دقائق ليعيد النشر. يعيد الكارت الفحص بعد ساعة."),
        ("10c-behind-switch-off", "نفسها والتحديث التلقائي مطفأ", "لا فحص كل ساعة، فيقول إن «Update now» هو من يعيد الفحص."),
        ("10b-still-behind", "ما زالت الصفوف ناقصة", "أحمر فقط إذا استمر النقص في دورة لاحقة وبعد 15 دقيقة على الأقل من الكتابة. يطلب التأكد من خانة «Automatically republish». العنوان يصبح «The add-in's link needs attention»."),
        ("11-stopped", "الرابط توقف", "Google أجاب 404 في فحص لاحق، مثلًا لو ألغيت النشر."),
        ("12-recheck-offline", "تعذّر الوصول أثناء الفحص", "ليس خطأ في الرابط؛ يعيد الفحص بعد ساعة."),
    ]),
    ("حالات أخرى", [
        ("13-edited", "عدّلت الرابط المحفوظ", "يعود الزر إلى Save، ويبقى الرابط القديم هو المحفوظ والمفحوص حتى ينجح حفظ الجديد."),
        ("14-recreated", "شيت جديد", "بعد إعادة الإنشاء يُفرَّغ الحقل لأن الرابط القديم لشيت لم يعد يُكتب."),
        ("15-engine-down", "المحرك متوقف", "الفحص لا يحتاج المحرك ولا تسجيل الدخول، فيبقى الرابط وفحصه كما هما."),
        ("22-height-320", "أقصر ارتفاع (400×320)", "آخر عنصر في الكارت يمكن الوصول إليه بالتمرير."),
    ]),
]


def main():
    IMG.mkdir(exist_ok=True)
    cards = []
    for title, states in GROUPS:
        cards.append(f'<h2>{html.escape(title)}</h2>')
        for name, head, text in states:
            for scheme in ("light", "dark"):
                src = SRC / f"{name}-{scheme}.png"
                assert src.exists(), src
                shutil.copy(src, IMG / src.name)
            cards.append(f"""<section class="state" id="{name}">
  <h3><span class="tag">{name.split('-')[0]}</span> {html.escape(head)}</h3>
  <p>{html.escape(text)}</p>
  <picture><source media="(prefers-color-scheme: dark)" srcset="img/{name}-dark.png">
  <img src="img/{name}-light.png" alt="{html.escape(head)}: 320 و400 و480 بكسل" loading="lazy"></picture>
</section>""")
    page = (HERE / "template.html").read_text(encoding="utf-8").replace("<!--STATES-->", "\n".join(cards))
    (HERE / "index.html").write_text(page, encoding="utf-8")
    print("states:", sum(len(s) for _, s in GROUPS))


if __name__ == "__main__":
    main()
