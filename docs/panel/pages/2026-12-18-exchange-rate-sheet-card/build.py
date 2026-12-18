"""The owner's decision page for #2186 (mbi-ask). Built from the mock-up's own states and
the contrast cards.py measured in the rendered panel; only the Arabic captions are typed.

python build.py <after-worktree> <before-worktree>
"""
import html
import importlib.util
import json
import sys
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
IMG = HERE / "img"
SITE = HERE / "site"
(SITE / "img").mkdir(parents=True, exist_ok=True)


def load(wt):
    spec = importlib.util.spec_from_file_location(f"m{abs(hash(wt))}", Path(wt) / "mockups/2186/mock2186.py")
    mod = importlib.util.module_from_spec(spec)
    argv = sys.argv
    sys.modules.pop("panel_harness", None)
    sys.path[:] = [x for x in sys.path if not x.endswith("tools")]
    sys.argv = [argv[0], wt, str(HERE / "_unused")]
    spec.loader.exec_module(mod)
    sys.argv = argv
    return mod


AFTER, BEFORE = load(sys.argv[1]), load(sys.argv[2])
M_AFTER = json.loads((IMG / "after-measures.json").read_text(encoding="utf-8"))
M_BEFORE = json.loads((IMG / "before-measures.json").read_text(encoding="utf-8"))
shown = []          # every number the page shows, with the value it must equal


def pic(tag, label, scheme):
    src = IMG / f"{tag}-{label}-{scheme}.png"
    assert src.exists(), src
    dst = SITE / "img" / f"{tag}-{label}-{scheme}.webp"
    if not dst.exists():
        Image.open(src).save(dst, "WEBP", quality=88, method=6)
    return f"img/{dst.name}"


def figure(tag, label, alt):
    a = html.escape(alt)
    return (f'<img class="l" src="{pic(tag, label, "light")}" alt="{a}" loading="lazy">'
            f'<img class="d" src="{pic(tag, label, "dark")}" alt="{a}" loading="lazy">')


def figure_place(which):
    for scheme in ("light", "dark"):
        assert (SITE / "img" / f"place-{which}-{scheme}.webp").exists()
    return (f'<img class="l" src="img/place-{which}-light.webp" alt="لوحة ScrapeX، تبويب Finance">'
            f'<img class="d" src="img/place-{which}-dark.webp" alt="لوحة ScrapeX، تبويب Finance">')


def ratio(measures, label, scheme):
    v = measures[f"{label}|{scheme}"]
    assert "rgba" not in v["bg"], (label, v)  # only an opaque ground gives a true ratio
    shown.append((f"{label}|{scheme}", v["ratio"]))
    return f'{v["ratio"]:.2f}'


def state_text(mod, name):
    s = mod.STATES[name]
    return s["title"], s["detail"]


# ---- what each state means, in his language (typed: the only typed text) -------------
WHEN = {
    "01-not-signed-in": ("لم تسجّل الدخول بجوجل بعد", "زر الإنشاء معطّل حتى تسجّل الدخول من زر الحساب."),
    "02-signed-out-sheet-made": ("خرجت من جوجل بعد إنشاء الشيت", "الرابط يبقى ظاهراً وصالحاً؛ «Update now» معطّل حتى تدخل."),
    "03-engine-down-no-sheet": ("المحرك متوقف ولا يوجد شيت", "لا يمكن قراءة الأسعار؛ شغّل المحرك من صفحة Engines."),
    "04-engine-down-sheet-made": ("المحرك متوقف والشيت موجود", "الرابط يبقى؛ التحديث ينتظر المحرك."),
    "05-no-rates-yet": ("لم تُجمع أسعار البنوك بعد", "شغّل مصادر البنوك من صفحة Run أولاً."),
    "06-not-created": ("الأسعار جاهزة والشيت لم يُنشأ", "زر «Create the sheet» مرة واحدة فقط."),
    "07-creating": ("أثناء الإنشاء", "يُنشأ الشيت في جذر Drive باسم mbi-lab Exchange Rates."),
    "08-writing-more": ("كتابة تاريخ طويل على دفعات", "يظهر فقط إن كان التاريخ أكثر من 20,000 صف؛ كل دفعة تُحفظ فلا يضيع شيء لو أُغلق كروم."),
    "09-written-auto-on": ("الحالة العادية: الشيت محدّث", "«Checked» = آخر فحص، و«Written» = آخر كتابة فعلية."),
    "10-written-auto-off": ("التحديث التلقائي مطفأ", "لا يتغير الشيت إلا حين تضغط «Update now»."),
    "11-updating": ("تحديث جارٍ", "من زرك أو من المؤقت كل ساعة؛ الزر معطّل حتى ينتهي."),
    "12-google-429": ("جوجل رفض: تجاوز الحصة، والتلقائي يعمل", "الفحص التالي بعد ساعة يحاول من جديد."),
    "12b-google-429-auto-off": ("جوجل رفض: تجاوز الحصة، والتلقائي مطفأ", "اضغط «Update now» بعد دقائق."),
    "13-google-403": ("جوجل رفض 403 بسبب الحدّ", "يُطبع سبب جوجل نفسه، ثم الخطوة."),
    "13b-google-403-permission": ("جوجل رفض 403 بسبب الصلاحية", "سجّل الدخول من جديد."),
    "14-background-failed": ("فشل تحديث تلقائي والبطاقة مغلقة", "لا يضيع الفشل بصمت: يبقى ظاهراً حتى ينجح تحديث."),
    "15-in-trash": ("الشيت في سلة Drive", "«Restore the sheet» يعيده بنفس الرابط، فلا تغيّر شيئاً في الأداة."),
    "16-not-found": ("جوجل لا يجد الشيت", "حُذف نهائياً أو أُزيل إذن ScrapeX؛ الإنشاء من جديد يعطي رابطاً جديداً."),
    "17-recreated": ("بعد إعادة الإنشاء", "تنبيه: الرابط جديد، استبدل القديم في config الأداة."),
    "18-other-account": ("دخلت بحساب جوجل آخر", "لا زر إنشاء، حتى لا يُنشأ شيت ثانٍ في الحساب الخطأ."),
    "19-publish-not-possible": ("جوجل لم يقبل النشر التلقائي", "خطوة واحدة يدوية من قائمة File، وكل تحديث يعيد الفحص."),
    "20-copied": ("بعد «Copy»", "«Copied» ثلاث ثوانٍ ثم يعود."),
    "21-copy-refused": ("المتصفح منع النسخ", "يقول لك كيف تنسخ بيدك."),
}
assert set(WHEN) == set(AFTER.STATES), set(AFTER.STATES) ^ set(WHEN)
GROUPS = [
    ("قبل الإنشاء", ["06-not-created", "07-creating", "08-writing-more", "05-no-rates-yet",
                     "01-not-signed-in", "03-engine-down-no-sheet"]),
    ("الاستخدام اليومي", ["09-written-auto-on", "10-written-auto-off", "11-updating", "20-copied",
                          "21-copy-refused"]),
    ("حين يتعطل شيء", ["12-google-429", "12b-google-429-auto-off", "13-google-403",
                       "13b-google-403-permission", "14-background-failed", "04-engine-down-sheet-made",
                       "02-signed-out-sheet-made"]),
    ("الشيت نفسه", ["15-in-trash", "16-not-found", "17-recreated", "18-other-account",
                    "19-publish-not-possible"]),
]
assert sorted(n for _, ns in GROUPS for n in ns) == sorted(AFTER.STATES)

PARTS = [
    ("Update now", "يكتب الجديد الآن. يظهر بعد إنشاء الشيت."),
    ("سطر الحالة", "جملة واحدة: ما حدث، ثم ما تفعله. «Checked» متى فُحص آخر مرة."),
    ("History", "عدد صفوف التبويب T_EXCHANGE_RATES: صف لكل تاريخ وعملتين ونوع سعر، لا يُحذف تاريخ قديم أبداً."),
    ("Latest day", "صفوف التبويب T_EXCHANGE_RATES_LATEST: آخر يوم لكل بنك، وعدد البنوك."),
    ("Written", "متى كُتب في الشيت فعلاً آخر مرة."),
    ("mbi-lab Exchange Rates", "يفتح الشيت في تبويب جديد. الاسم لا يحوي كلمة ScrapeX."),
    ("Link for the add-in + Copy", "رابط TSV للتبويب T_EXCHANGE_RATES. تنسخه مرة وتلصقه في config الأداة."),
    ("Keep the sheet up to date", "المفتاح التلقائي: فحص كل ساعة وكروم مفتوح، والبطاقة مفتوحة أو مغلقة. لا كتابة في جوجل إلا عند جديد."),
]

w = AFTER.WRITTEN
facts = f"{w['facts'][0]} · {w['facts'][1]}"
CHANGES = [
    ("لون «جارٍ» كان باهتاً لا يُقرأ",
     f"نص الحالة الصفراء كان بنسبة تباين {ratio(M_BEFORE, '05-creating', 'light')}:1 في الوضع الفاتح، "
     f"والحد الأدنى 4.5. صار الكلام بلون النص العادي والنقطة صفراء: {ratio(M_AFTER, '07-creating', 'light')}:1 "
     f"(والداكن {ratio(M_AFTER, '07-creating', 'dark')}:1). الإصلاح في المكوّن المشترك، فتحسّنت بطاقة Google Finance أيضاً.",
     ("before", "05-creating"), ("after", "07-creating")),
    ("«متى كُتب» و«متى فُحص» صارا شيئين",
     f"كان السطر يقول «{state_text(BEFORE, '07-written-auto-on')[1]}» حتى لو فُحص الآن ولم يوجد جديد. "
     f"الآن يقول «{w['detail']}»، وخانة جديدة «Written» = «{w['facts'][2]}». عدد البنوك انتقل إلى خانة Latest day "
     f"({w['facts'][1]}). وزر «Copy» صار زراً بإطار وأيقونة بارتفاع 26 بكسل، كما في Supabase.",
     ("before", "07-written-auto-on"), ("after", "09-written-auto-on")),
    ("رفض جوجل: السبب ثم الخطوة",
     f"كان العنوان جملة طويلة من ثلاثة أسطر. الآن: «{state_text(AFTER, '12-google-429')[0]}» ثم «{state_text(AFTER, '12-google-429')[1]}»، "
     "وإن كان التلقائي مطفأ تتغير الخطوة إلى «Press Update now in a few minutes».",
     ("before", "09-google-refused"), ("after", "12-google-429")),
    ("لا «Please wait» بعد اليوم",
     f"كل حالة انتظار تقول ما يجري وكم: «{state_text(AFTER, '08-writing-more')[0]}» · «{state_text(AFTER, '08-writing-more')[1]}».",
     ("before", "06-writing-more"), ("after", "08-writing-more")),
    ("الشيت المحذوف: ثلاث حالات بدل حالة واحدة تخمّن السبب",
     "كانت البطاقة تقول «حُذف» بينما قد يكون في السلة أو في حساب آخر. الآن: في السلة → «Restore the sheet» بنفس الرابط؛ "
     "غير موجود → إنشاء جديد مع تنبيه أن الرابط تغيّر؛ حساب آخر → لا زر إنشاء.",
     ("before", "10-sheet-deleted"), ("after", "15-in-trash")),
]

NEW = ["02-signed-out-sheet-made", "03-engine-down-no-sheet", "11-updating", "12b-google-429-auto-off",
       "13-google-403", "13b-google-403-permission", "14-background-failed", "16-not-found",
       "17-recreated", "18-other-account", "21-copy-refused"]
for n in NEW:
    assert n in AFTER.STATES and n not in BEFORE.STATES, n
n_states = len(AFTER.STATES)
shown.append(("states", n_states))
shown.append(("new", len(NEW)))


def card_block(name):
    title, detail = state_text(AFTER, name)
    when, why = WHEN[name]
    return (f'<figure class="st"><div class="shot">{figure("after", name, when)}</div>'
            f'<figcaption><b>{html.escape(when)}</b><span>{html.escape(why)}</span>'
            f'<small dir="ltr">{html.escape(title)} · {html.escape(detail)}</small></figcaption></figure>')


page = f"""<!DOCTYPE html>
<html lang="ar" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>بطاقة شيت أسعار الصرف: للاعتماد</title>
<meta name="claude:search" content="A design approval page for a side-panel card that creates and keeps a Google Sheet of central-bank exchange rates. It shows the final card, each change made after review side by side, and every state the card can show, in light and dark. Also called a mock-up review or design sign-off.">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans+Arabic:wght@400;600;700&display=swap" rel="stylesheet">
<style>
:root{{color-scheme:light dark;--bg:light-dark(#fff,#070f26);--band:#0b1f4b;--ink:light-dark(#0b1424,#e8ecf6);--mut:light-dark(#4a5470,#a9b3cc);--line:light-dark(#dfe3ee,#1f2b4d);--acc:#e0115f;--panel:light-dark(#f4f6fb,#0e1a3a)}}
:root[data-theme=light]{{color-scheme:light}}:root[data-theme=dark]{{color-scheme:dark}}
*{{box-sizing:border-box;min-width:0}}
body{{margin:0;background:var(--bg);color:var(--ink);font:16.5px/1.7 "IBM Plex Sans Arabic",system-ui,sans-serif;overflow-x:clip}}
header{{background:var(--band);color:#fff;padding:36px 16px 28px}}
.w{{max-width:1240px;margin:auto;padding:0 16px}}
h1{{font-size:clamp(30px,5vw,46px);line-height:1.15;margin:0 0 10px}}
h2{{font-size:28px;line-height:1.2;margin:44px 0 6px}}
header p{{max-width:70ch;margin:0;color:#d6ddf0}}
.lead{{color:var(--mut);max-width:72ch;margin:0 0 18px}}
.hero{{display:grid;grid-template-columns:minmax(0,420px) minmax(0,1fr);gap:28px;align-items:start;margin-top:28px}}
.shot img,.widths img{{width:100%;height:auto;display:block;border-radius:10px;border:1px solid var(--line);background:#fff}}
img.d{{display:none}}body.dark img.d{{display:block}}body.dark img.l{{display:none}}
ol.parts{{margin:0;padding:0;list-style:none;counter-reset:p}}
ol.parts li{{counter-increment:p;padding:10px 0;border-bottom:1px solid var(--line);display:grid;grid-template-columns:34px 1fr;gap:10px}}
ol.parts li::before{{content:counter(p);background:var(--acc);color:#fff;border-radius:50%;width:28px;height:28px;display:grid;place-items:center;font-weight:700;font-size:14px}}
ol.parts b{{display:block;direction:ltr;text-align:right}}
.chg{{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:18px;padding:22px 0;border-bottom:1px solid var(--line)}}
.chg h3{{grid-column:1/-1;margin:0;font-size:20px}}.chg p{{grid-column:1/-1;margin:0;color:var(--mut);max-width:80ch}}
.tag{{display:inline-block;font-size:13px;font-weight:700;margin-bottom:6px;padding:1px 10px;border-radius:99px}}
.was{{background:light-dark(#eceef3,#1f2b4d);color:var(--mut)}}.now{{background:var(--acc);color:#fff}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:22px;margin-top:10px}}
.st{{margin:0}}.st figcaption{{display:grid;gap:2px;margin-top:8px}}.st span{{color:var(--mut);font-size:15px}}
.st small{{color:var(--mut);font-size:13px;text-align:left;direction:ltr}}
.new{{color:var(--acc);font-weight:700;font-size:13px}}
.widths{{display:grid;grid-template-columns:320fr 400fr 480fr;gap:16px;align-items:start}}
.widths figure{{margin:0}}.widths figcaption{{text-align:center;color:var(--mut);font-size:14px}}
.bar{{position:sticky;top:0;z-index:2;background:var(--bg);border-bottom:1px solid var(--line)}}
.bar .w{{display:flex;flex-wrap:wrap;gap:6px 16px;align-items:center;padding-block:8px}}
.bar a{{color:var(--ink);text-decoration:none;font-size:15px}}.bar a:hover{{color:var(--acc)}}
button{{font:inherit;min-height:44px;padding:0 16px;border-radius:99px;border:1px solid var(--line);background:var(--panel);color:var(--ink);cursor:pointer;margin-inline-start:auto}}
button:focus-visible,a:focus-visible{{outline:3px solid var(--acc);outline-offset:2px}}
.decide{{background:var(--panel);border-radius:14px;padding:22px;margin:44px 0 60px}}
.decide ol{{margin:8px 0 0;padding-inline-start:20px}}.decide li{{margin:8px 0}}
.rec{{color:var(--acc);font-weight:700}}
.note{{font-size:14px;color:var(--mut)}}
.cmp{{width:100%;border-collapse:collapse;margin:8px 0 12px;font-size:15.5px}}.cmp th,.cmp td{{text-align:start;vertical-align:top;padding:10px;border-bottom:1px solid var(--line)}}.cmp thead th{{background:var(--band);color:#fff}}.cmp tbody th{{width:7em;color:var(--mut)}}
@media(max-width:600px){{.cmp{{font-size:14px}}.cmp th,.cmp td{{padding:6px}}}}
@media(max-width:760px){{.hero,.chg{{grid-template-columns:minmax(0,1fr)}}.widths{{grid-template-columns:minmax(0,1fr)}}}}
</style></head><body>
<header><div class="w">
<h1>بطاقة «شيت أسعار الصرف» — جاهزة لاعتمادك</h1>
<p>بطاقة جديدة في آخر صفحة Finance. تنشئ في Drive شيتاً باسم mbi-lab Exchange Rates مرة واحدة، تكتب فيه أسعار البنوك المركزية، تنشره، وتعطيك رابط TSV تلصقه في config الأداة. مفتاح واحد يبقيه محدّثاً كل ساعة وكروم مفتوح.</p>
</div></header>
<nav class="bar"><div class="w"><a href="#where">أين تظهر</a><a href="#final">الشكل النهائي</a><a href="#changes">ما تغيّر بعد المراجعة</a><a href="#states">كل الحالات ({n_states})</a><a href="#widths">العروض الثلاثة</a><a href="#decide">القرار</a>
<button id="theme" type="button" aria-pressed="false">عرض الوضع الداكن</button></div></nav>
<main class="w">
<section id="where"><h2>أين تظهر؟ ليست تبويباً جديداً</h2>
<p class="lead">هي بطاقة رابعة داخل تبويب Finance الموجود (أيقونة الخط الصاعد في الشريط الجانبي)، تحت بطاقات Google Finance الثلاث. لا يُضاف تبويب ولا أيقونة.</p>
<div class="widths" style="grid-template-columns:1fr 1fr"><figure>{figure_place("top")}<figcaption>أعلى تبويب Finance اليوم: بطاقات Google Finance</figcaption></figure><figure>{figure_place("bottom")}<figcaption>آخر التبويب: البطاقة الجديدة</figcaption></figure></div>
<h3>ما الفرق بينها وبين Google Finance؟</h3>
<p class="lead">شيئان منفصلان لا يلمس أحدهما الآخر: مصدر مختلف، جدول مختلف، ومستخدم مختلف.</p>
<table class="cmp"><thead><tr><th></th><th>Google Finance (الموجودة)</th><th>شيت أسعار الصرف (الجديدة)</th></tr></thead><tbody>
<tr><th>المصدر</th><td>موقع Google Finance: سعر السوق</td><td>10 بنوك مركزية: السعر الرسمي المنشور</td></tr>
<tr><th>ماذا يُجمع</th><td>سعر كل عملة تختارها مقابل الدولار فقط</td><td>كل ما تنشره البنوك: كل زوج عملات، شراء وبيع ورسمي ومتوسط وربط، نحو 269 صفاً يومياً</td></tr>
<tr><th>أين يُحفظ</th><td>جدول currency_rate في المحرك</td><td>جدول جديد exchange_rate في المحرك (من #2187)</td></tr>
<tr><th>من يستخدمه</th><td>ScrapeX نفسه، ليحسب «قيمة تقديرية بالدولار» لأسعار المنتجات</td><td>أداة RateX في Excel، عبر الشيت، لتحوّل كل سعر بسعر يومه</td></tr>
<tr><th>أين يذهب</th><td>يبقى داخل ScrapeX</td><td>شيت جوجل mbi-lab Exchange Rates منشور برابط TSV</td></tr>
<tr><th>متى يتحدث</th><td>المحرك يفحص كل 6 ساعات افتراضياً</td><td>البنوك تُجمع يومياً، والشيت يُحدَّث خلال ساعة من وجود جديد</td></tr>
</tbody></table>
<p class="note">عنوان الصفحة ما زال «Google Finance» فوق البطاقتين. تغيير العنوان إلى «Exchange rates» مثلاً سؤال مفتوح في دراسة الصفحة #1569، ولا يغيّره هذا العمل.</p>
</section>
<section id="final"><h2>الشكل النهائي</h2>
<p class="lead">هذه هي البطاقة في حالتها العادية، مأخوذة من لوحة ScrapeX الحقيقية (نفس الخطوط والألوان والمكوّنات)، بعرض 400 بكسل. الأرقام مثال: يومان من أسعار البنوك العشرة (269 صفاً في اليوم).</p>
<div class="hero"><div class="shot">{figure("after", "09-written-auto-on", "البطاقة في حالتها العادية")}</div>
<ol class="parts">{"".join(f"<li><div><b>{html.escape(a)}</b>{html.escape(b)}</div></li>" for a, b in PARTS)}</ol></div>
</section>
<section id="changes"><h2>ما تغيّر بعد المراجعة المستقلة</h2>
<p class="lead">راجعها مراجع مستقل أربع جولات. الأولى وجدت 5 أخطاء لازمة و8 مستحسنة؛ الأخيرة لم تجد شيئاً. هنا كل تغيير تراه بعينك: يميناً قبل، ويساراً بعد.</p>
{"".join(f'<article class="chg"><h3>{html.escape(t)}</h3><p>{html.escape(d)}</p><div><span class="tag was">قبل</span><div class="shot">{figure(b[0], b[1], "قبل")}</div></div><div><span class="tag now">بعد</span><div class="shot">{figure(a[0], a[1], "بعد")}</div></div></article>' for t, d, b, a in CHANGES)}
</section>
<section id="states"><h2>كل الحالات: {n_states}</h2>
<p class="lead">كل ما يمكن أن تراه البطاقة، مجمّعاً. {len(NEW)} حالة منها جديدة أضافتها المراجعة (معلّمة «جديدة»). تحت كل صورة: متى تظهر، وماذا تفعل.</p>
{"".join(f'<h3>{html.escape(g)}</h3><div class="grid">' + "".join(card_block(n).replace("<b>", '<b>' + ('<span class="new">جديدة · </span>' if n in NEW else ''), 1) for n in ns) + '</div>' for g, ns in GROUPS)}
</section>
<section id="widths"><h2>العروض الثلاثة</h2>
<p class="lead">نفس الحالة بعرض 320 و400 و480 بكسل، أضيق وأعرض ما تكون عليه اللوحة. في 320 تنزل الخانات الثلاث تحت بعضها، والرابط يُقصّ لكن «Copy» تنسخه كاملاً.</p>
<div class="widths"><figure>{figure("after", "written-320", "320")}<figcaption>320</figcaption></figure><figure>{figure("after", "09-written-auto-on", "400")}<figcaption>400</figcaption></figure><figure>{figure("after", "written-480", "480")}<figcaption>480</figcaption></figure></div>
</section>
<section id="decide" class="decide"><h2 style="margin-top:0">القرار</h2>
<ol><li><span class="rec">أعتمد، ابدأ البناء (موصى)</span> — المفتاح يفحص كل ساعة: 24 طلباً للمحرك يومياً، ولا كتابة في جوجل إلا عند جديد، فتظهر أسعار اليوم في الشيت خلال ساعة من جمعها. يُبنى في PR واحد فوق #2187، ويحتاج إصدار امتداد جديد (صلاحية alarms) مع نسخة المحرك.</li>
<li>أعتمد، لكن الفحص كل 6 ساعات — 4 طلبات يومياً بدل 24، وقد تتأخر أسعار اليوم في الشيت حتى 6 ساعات.</li>
<li>تعديل — اكتب ما تريد تغييره.</li></ol>
<p class="note">لم يُتحقق بعد: هل يقبل جوجل النشر التلقائي بصلاحيتنا، وشكل رابط TSV بالضبط. أتحقق منهما أثناء البناء؛ إن تعذّر النشر تظهر حالة «جوجل لم يقبل النشر التلقائي» بخطوتها اليدوية.</p>
</section>
<p class="note">صُنعت الصور من لوحة ScrapeX نفسها عبر tools/panel_harness.py، وقيست نسب التباين من الصفحة المرسومة. التفاصيل الكاملة على GitHub في الدراسة #2186.</p>
</main>
<script>{{
const b=document.getElementById("theme");
b.addEventListener("click",()=>{{const on=document.body.classList.toggle("dark");b.setAttribute("aria-pressed",String(on));b.textContent=on?"عرض الوضع الفاتح":"عرض الوضع الداكن";}});
}}</script>
</body></html>
"""
# Every number the page shows from the model is on the page.
for key, value in shown:
    text = f"{value:.2f}" if isinstance(value, float) else str(value)
    assert text in page, (key, text)
(SITE / "index.html").write_text(page, encoding="utf-8")
print("written", SITE / "index.html", len(list((SITE / "img").glob("*.webp"))), "images;",
      "checked", len(shown), "numbers")
