import json,pathlib
H=pathlib.Path(__file__).parent; T=json.loads((H/'text.json').read_text(encoding='utf8'))
D=lambda l:'rtl' if l=='ar' else 'ltr'
def short(l): t=T[l]; return f'<div class="t" lang="{l}" dir="{D(l)}"><h3>{t["title"]}</h3>'+''.join(f'<p>{x}</p>' for x in t['short'])+'</div>'
def para(b):
    li=[x[2:] for x in b if x.startswith('- ')]
    return '<ul>'+''.join(f'<li>{x}</li>' for x in li)+'</ul>' if li else ''.join(f'<p>{x}</p>' for x in b)
def full(l): t=T[l]; return f'<div class="t" lang="{l}" dir="{D(l)}">'+''.join(f'<h3>{h}</h3>{para(x)}' for h,x in t['full'])+'</div>'
css=''':root{color-scheme:light dark;--bg:light-dark(#fff,#141517);--ink:light-dark(#111,#f2f2f2);--soft:light-dark(#eef0f2,#24262a);--mute:light-dark(#55585e,#a9adb4);--go:light-dark(#0a7a4b,#3ecf8e)}
:root[data-theme=light]{color-scheme:light}:root[data-theme=dark]{color-scheme:dark}*{box-sizing:border-box;min-width:0}
body{margin:0;background:var(--bg);color:var(--ink);font:17px/1.75 'IBM Plex Sans Arabic',Tahoma,sans-serif}main{max-width:1060px;margin:auto;padding:28px 16px 60px}
h1{font-size:clamp(28px,5vw,42px);line-height:1.3;margin:0 0 10px}h2{font-size:24px;margin:44px 0 10px}h3{margin:0 0 8px;font-size:19px}p,li{max-width:46em}
.q{background:var(--soft);padding:18px 20px;border-inline-start:4px solid var(--go);margin:24px 0}.q ul{margin:6px 0 0}
a{color:var(--go)}.two{display:grid;grid-template-columns:1fr 1fr;gap:20px}.t{background:var(--soft);padding:18px 20px}.t p{margin:0 0 10px}figure{margin:0}figure img{width:100%;max-width:400px;display:block;margin:auto;border:1px solid var(--soft)}figcaption{color:var(--mute);font-size:15px;text-align:center;padding-top:8px}
@media(max-width:720px){.two{grid-template-columns:1fr}}'''
page=f'''<!DOCTYPE html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><title>بيان الاستخدام المسؤول</title><meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans+Arabic:wght@400;600&display=swap"><style>{css}</style></head><body><main>
<h1>بيان الاستخدام المسؤول في ScrapeX</h1><p>النسخة الرابعة، 2 يناير 2027 · <a href="rev-3.html">التالتة</a> · <a href="rev-2.html">التانية</a> · <a href="rev-1.html">الأولى</a></p>
<p>اتكتب من جديد على طريقة سياسات استخدام أدوات الذكاء الاصطناعي: أداة قوية، واحد يعمّر بيها وواحد يخرّب. ما اتنشرش منها حاجة، و<b>ما راجعهاش محامي.</b></p>
<div class="q"><b>موافق على الكلام ده؟</b><ul><li><b>أيوه، زي ما هو (الأفضل)</b></li><li>أيوه، بس عندي تعديل في الكلام</li></ul></div>
<h2>اللي بيظهر على الشاشة</h2><div class="two">{short('ar')}{short('en')}</div>
<h2>شكله جوه البرنامج</h2><div class="two"><figure><img src="ar.png" alt="الشاشة القصيرة بالعربي"><figcaption>أول ما البرنامج يتفتح</figcaption></figure><figure><img src="ar-full.png" alt="النص الكامل بالعربي"><figcaption>بعد «قراءة النص الكامل»</figcaption></figure></div>
<p>نفس الشاشة بالإنجليزي: <a href="en.png">الصورة</a>.</p>
<h2>الخطوة التانية: شروط كل موقع</h2><p>دي تتبني بعد الأولى على طول. الشركات بتغيّر سياساتها، فكل مصدر بيحتفظ بتاريخ آخر مراجعة. لو المراجعة قدمت، البرنامج يطلبها تاني قبل ما يجمع.</p>
<div class="two"><figure><img src="terms-fresh.png" alt="مصدر اتراجعت شروطه"><figcaption>بعد المراجعة: التاريخ متسجل</figcaption></figure><figure><img src="terms-old.png" alt="مراجعة قديمة"><figcaption>بعد 90 يوم: المراجعة قدمت، فبيطلبها تاني</figcaption></figure></div>
<p>الـ90 يوم اقتراح مننا، ومش من مصدر. الرسم بالإنجليزي زي باقي البرنامج.</p>
<h2>النص الكامل</h2><div class="two">{full('ar')}{full('en')}</div>
<h2>هيشتغل إزاي</h2><ul>
<li>اللي يدوس «ليس الآن» يقدر يشوف البيانات اللي عنده، بس ما يقدرش يجمع.</li>
<li>القبول بيتحفظ بتاريخه ورقم نسخة النص. لو الكلام اتغير، بيسأل تاني.</li>
<li>التشغيل بمواعيد: لو محدش قبل، بيتكتب إن الجمع ما بدأش والسبب إيه.</li>
<li>النص يفضل موجود في صفحة الحساب، وفي ملف لوحده على GitHub.</li>
<li><b>عندك إنت كمان:</b> هيسألك مرة واحدة بعد التحديث، ومواعيد الجمع بتاعتك هتقف لحد ما تقبل.</li></ul>
<h2>لازم تعرف</h2><ul>
<li><b>الرخصة MIT ما بتمنعش أي استخدام.</b> عشان كده النص بيقول إيه اللي المطوّر ما يقبلوش، وما بيدّعيش إنه بيغيّر الرخصة.</li>
<li><b>18 مصدر من 25 في القايمة الأساسية بييجوا مفعّلين.</b> مفيش حاجة بتتجمع لوحدها، والنص بيقول إن التفعيل مش إذن.</li>
<li><b>robots.txt:</b> فاضل زي ما هو، زي ما قلت، والنص بيقوله بصراحة.</li></ul>
<h2>بنينا الصياغة على إيه</h2><ul>
<li><a href="https://www.anthropic.com/legal/aup">سياسة استخدام Claude</a>، سارية من 8 ديسمبر 2026: بتبدأ بالغرض، وبعده الممنوعات واحدة واحدة.</li>
<li><a href="https://openai.com/policies/usage-policies/">سياسة OpenAI</a>، سارية من 17 ديسمبر 2026: بتشرح السبب، وبتكلم المستخدم مباشرة.</li>
<li><a href="https://policies.google.com/terms/generative-ai/use-policy">سياسة Google</a>، آخر تعديل 17 ديسمبر 2024: قصيرة ومرقّمة.</li>
<li><a href="https://github.com/firecrawl/firecrawl">Firecrawl</a>: أداة جمع بيانات، بتحمّل المستخدم المسؤولية في فقرة واحدة.</li></ul>
<p>أخدنا منهم الترتيب والنبرة، والكلام كلامنا. وقارئ مستقل قارن اللغتين، وتعديلاته دخلت. مثلًا: الموافقة المكتوبة ممكن يكون ليها مدة، فالنص بيقول كده.</p>
</main></body></html>'''
(H/'index.html').write_text(page,encoding='utf8')
