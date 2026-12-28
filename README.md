# NOVA AK — عقل التفكير (Qwen2.5-0.5B)

نسخة من Qwen2.5-0.5B مخصصة **للتفكير فقط**: منطق + رياضيات + تحقق.
بدون تدريب — القوة من الخوارزميات + إمكانية توصيل أي وزن خارجي.

## التشغيل
1. شغّل `start.bat` (يشغّل الخادم على المنفذ 8767 ويفتح المتصفح).
2. أو: `python server.py` ثم افتح http://127.0.0.1:8767

يستخدم نفس أوزان Qwen2.5-0.5B الموجودة (بدون نسخ 1GB إضافي):
`D:/NOVA AK/model` ← أو `C:/Users/DELL/Downloads/nova_cg_model` ← أو `D:/NOVA CG/model`.

## شو يعمل NOVA AK؟
1. يفهم السؤال ويصنفه (رياضيات / منطق / تقني / تفسير / قرار / عام).
2. يحسب الرياضيات بدقة بخوارزميات: عمليات، نسب مئوية، متوسط، معادلات خطية.
3. يستنتج منطقياً (إذا...فإن / modus ponens و tollens).
4. يطلب من النموذج خطوات تفكير منظمة ثم يفصل «الجواب النهائي».
5. يفحص الجواب: فاضي؟ سؤال بدل جواب؟ تناقض مع الناتج المحسوب؟ يكرر زائد؟ ويصحح.
6. يرجّع خطوات التفكير + الخلاصة + نسبة الثقة.

## توصيل أي وزن خارجي (Attach)
من زر «🔌 وزن خارجي» بالواجهة، أو `POST /api/attach {"model": "..."}`، أو حقل `model` في `external.json`، أو متغير البيئة `NOVA_AK_EXTERNAL`.

يقبل:
- **ملف GGUF**: `D:/models/qwen2.5-7b-instruct-q4_k_m.gguf` (عبر llama_cpp)
- **مجلد نموذج transformers** (محلي أو اسم من HuggingFace): `Qwen/Qwen2.5-7B-Instruct`
- **رابط OpenAI-compatible** (Ollama / LM Studio / vLLM): `http://127.0.0.1:11434/v1|qwen2.5:7b`
  - مفتاح API اختياري: متغير البيئة `NOVA_AK_KEY`.

عند الاتصال يصير كل التفكير يستخدم الوزن الخارجي مع نفس طبقة المنطق والتحقق.
للفصل: زر «افصل» أو `POST /api/detach`.

## API
- `GET /api/status` → {ready, base_model, external, external_ready, external_loading, external_error}
- `POST /api/think {"prompt": "..."}` → {answer, steps[], confidence, issues[], kind, used}
- `POST /api/attach {"model": "..."}` / `POST /api/detach`

## السرعة
- **فوري (أقل من ثانية):** أي سؤال رياضيات أو منطق ينحل بالخوارزمية مباشرة بدون تشغيل النموذج.
- **الأسئلة العامة:** عبر GGUF q4_k_m من `C:/Users/DELL/Downloads/nova_models/qwen2.5-0.5b-instruct-q4_k_m.gguf` بواسطة llama.cpp (أسرع بكتير من transformers fp32).
- احذف الملف أو غيّر المسار بـ `NOVA_GGUF` فيرجع لـ transformers fp32 تلقائياً.

## الفلاشة وجهاز ثاني (Portable)
- حط أي ملف `.gguf` في مجلد `models` جنب التطبيق (`NOVA AK\models`) أو في `NOVA models` على الفلاشة، والبرنامج يلاقيه لحاله على أي جهاز.
- ترتيب البحث: `NOVA_GGUF` ← `models` جنب التطبيق ← `models` / `model` / `NOVA models` على كل القرص ← التنزيلات.
- GGUF موجود حالياً في `D:\NOVA models\qwen2.5-0.5b-instruct-q4_k_m.gguf` (نسخة على الفلاشة) ونسخة على `C:\Users\DELL\Downloads\nova_models`.
- على الجهاز الثاني بيحتاج Python مع الحزم (`torch`, `transformers`, `llama_cpp`).

## الثيمات
- شكل الشات يتغير حسب الوزن المتصل: Qwen (سماوي)، DeepSeek (أزرق/بنفسجي)، Claude (تراكوتا)، OpenAI (أخضر)، Gemini، Gemma، Llama، Mistral، Phi، GLM، Kimi، Grok، وNOVA (ذهبي).

## ملاحظة صادقة
- الأوزان نفسها (0.5B) ما تغيّرت — المكسب من طبقة التفكير الخوارزمية ومن الوزن الخارجي اللي بتوصله.
- الأسئلة العامة (غير الحساب والمنطق) سرعتها وجودتها حسب النموذج: 0.5B سريع بس فهمه محدود. لوزن «جبّار» فعلي وصّل وزن أكبر من زر «وزن خارجي».
- لوزن «جبار» حقيقي لازم وزن أكبر (GGUF 7B/14B عبر llama_cpp) أو GPU/تدريب — نفس المحرك يشتغل معه فوراً.
