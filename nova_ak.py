# -*- coding: utf-8 -*-
"""NOVA AK — عقل تفكير منطقي فوق Qwen2.5-0.5B (بدون تدريب).

NOVA AK = نسخة مخصصة للتفكير فقط:
  1) يفهم السؤال ويصنفه ويفككه.
  2) يحسب الرياضيات والمنطق بدقة بخوارزميات (بدون تخمين).
  3) يطلب من النموذج (Qwen2.5-0.5B أو أي وزن خارجي متصل) خطوات استنتاج منظمة.
  4) يفحص الجواب (فاضي؟ سؤال بدل جواب؟ تناقض مع الحساب؟) ويصححه.
  5) يرجّع خطوات التفكير + الخلاصة + نسبة الثقة.

التوصيل بأي وزن خارجي (attach):
  - مجلد نموذج transformers (محلي أو اسم على HuggingFace).
  - ملف GGUF (عبر llama_cpp).
  - رابط OpenAI-compatible (Ollama / LM Studio / vLLM):  http://host:port/v1|model_name
"""

import re
import ast
try:
    import jordan as _jordan
except Exception:
    _jordan = None
import json
import os
import operator
import threading

# ---------------- 0) تطبيع النص ----------------

_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def normalize(s):
    s = (s or "").translate(_AR_DIGITS)
    s = re.sub(r"[\u064B-\u0652\u0670\u0640]", "", s)
    for a, b in (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ة", "ه"), ("ى", "ي"), ("ؤ", "و"), ("ئ", "ي")):
        s = s.replace(a, b)
    return s.strip()


# ---------------- 1) خوارزمية الرياضيات ----------------

_BIN = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Pow: operator.pow, ast.Mod: operator.mod,
    ast.FloorDiv: operator.floordiv,
}


def _num(v):
    if isinstance(v, float):
        if abs(v - round(v)) < 1e-9:
            return str(int(round(v)))
        return str(round(v, 6)).rstrip("0").rstrip(".")
    return str(v)


def _eval_expr(expr):
    expr = expr.replace("×", "*").replace("÷", "/").replace("^", "**")
    expr = re.sub(r"\s+", "", expr)
    if not expr or not re.fullmatch(r"[\d\.\+\-\*/\(\)]+", expr):
        return None
    try:
        node = ast.parse(expr, mode="eval").body

        def ev(n):
            if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
                return n.value
            if isinstance(n, ast.BinOp) and type(n.op) in _BIN:
                return _BIN[type(n.op)](ev(n.left), ev(n.right))
            if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
                return -ev(n.operand)
            if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.UAdd):
                return ev(n.operand)
            raise ValueError("unsupported")

        return ev(node)
    except Exception:
        return None


_N = r"(\d+(?:\.\d+)?)"


def math_facts(text):
    """يرجع قائمة نتائج محسوبة بدقة: [{'expr', 'result', 'desc'}]."""
    t = normalize(text)
    out = []

    def add(expr, val, desc, how=""):
        if val is None:
            return
        try:
            if isinstance(val, float) and (val != val or abs(val) == float("inf")):
                return
        except Exception:
            return
        if not any(o["result"] == _num(val) for o in out):
            out.append({"expr": expr, "result": _num(val), "desc": desc,
                        "how": how or (expr + " = " + _num(val))})

    # نسبة مئوية: 25% من 80
    for m in re.finditer(_N + r"\s*(?:%|بالميه|بالمئه|في الميه|من الميه)\s*من\s*" + _N, t):
        p, n = float(m.group(1)), float(m.group(2))
        r = p / 100.0 * n
        add(f"{_num(p)}% من {_num(n)}", r, "نسبة مئوية",
            f"{_num(p)}% من {_num(n)} = ({_num(p)} ÷ 100) × {_num(n)} = {_num(r)}")

    # نسبة عكسية: 20 من 80 كم بالمئة
    m = re.search(_N + r"\s*من\s*" + _N + r"\s*(?:كم|شو)?\s*(?:بالميه|بالمئه|في الميه|%|نسبه)", t)
    if m:
        part, whole = float(m.group(1)), float(m.group(2))
        if whole:
            r = part / whole * 100.0
            add(f"{_num(part)} من {_num(whole)} بالميه", r, "نسبة عكسية",
                f"({_num(part)} ÷ {_num(whole)}) × 100 = {_num(r)}%")

    # متوسط / معدل
    m = re.search(r"(?:متوسط|معدل)\s*((?:\d+(?:\.\d+)?)(?:\s*(?:و|,|،|\+)\s*\d+(?:\.\d+)?)+)", t)
    if m:
        nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", m.group(1))]
        if nums:
            add("متوسط " + "، ".join(_num(x) for x in nums), sum(nums) / len(nums), "متوسط حسابي")

    # مجموع / فرق / ضرب / قسمة (كلمات)
    for pat, sym, fn, desc in (
        (r"(?:مجموع|جمع|ناتج جمع)\s+" + _N + r"\s+(?:و|مع|\+)\s*" + _N, "+", lambda a, b: a + b, "جمع"),
        (r"(?:الفرق بين|فرق|ناتج طرح)\s+" + _N + r"\s+(?:و|من)\s*" + _N, "-", lambda a, b: a - b, "طرح"),
        (r"(?:حاصل ضرب|ضرب|ناتج ضرب)\s+" + _N + r"\s*(?:في|×|\*|و)\s*" + _N, "*", lambda a, b: a * b, "ضرب"),
        (r"(?:قسمه|ناتج قسمه|اقسم)\s+" + _N + r"\s*(?:علي|على|÷)\s*" + _N, "/", lambda a, b: (a / b if b else None), "قسمة"),
    ):
        m = re.search(pat, t)
        if m:
            a, b = float(m.group(1)), float(m.group(2))
            try:
                add(f"{_num(a)} {sym} {_num(b)}", fn(a, b), desc)
            except Exception:
                pass

    # تعبير بعمليات بكلمات: 5 زائد 3
    m = re.fullmatch(r"\s*" + _N + r"\s*(زايد|زائد|ناقص|ضرب في|ضرب|في|مقسوم علي|مقسوم على|قسمه علي|قسمه على)\s*" + _N + r"\s*", t)
    if m:
        a, w, b = float(m.group(1)), m.group(2), float(m.group(3))
        if w in ("زايد", "زائد"):
            add(f"{_num(a)} + {_num(b)}", a + b, "جمع")
        elif w == "ناقص":
            add(f"{_num(a)} - {_num(b)}", a - b, "طرح")
        elif w in ("ضرب", "ضرب في", "في"):
            add(f"{_num(a)} * {_num(b)}", a * b, "ضرب")
        elif b:
            add(f"{_num(a)} / {_num(b)}", a / b, "قسمة")

    # معادلة خطية: 2س + 3 = 11  أو 2x+3=11
    m = re.search(r"([+-]?\d*)\s*([xsس])\s*([+-]\s*\d+)?\s*=\s*([+-]?\d+)", t, re.I)
    if m:
        a_s = m.group(1) or "1"
        a = -1.0 if a_s == "-" else (1.0 if a_s == "+" else float(a_s))
        try:
            b = float((m.group(3) or "0").replace(" ", ""))
            c = float(m.group(4).replace(" ", ""))
            if a != 0:
                x = (c - b) / a
                add(f"{m.group(2)} = ({_num(c)} - {_num(b)}) / {_num(a)}", x, "حل معادلة")
        except Exception:
            pass

    # تعبير حسابي مباشر: "احسب 12 * (3 + 4)" أو "12+8"
    t0 = t
    for lead in ("احسب", "كم يساوي", "شو ناتج", "شو الناتج", "ناتج", "يساوي", "كم"):
        t0 = t0.replace(lead, " ")
    t0 = t0.replace("×", "*").replace("÷", "/").replace("^", "**")
    if "=" in t0:
        t0 = t0.split("=")[0]
    t0 = t0.replace("؟", " ").replace("?", " ").strip()
    if re.fullmatch(r"[\d\s\.\+\-\*/\(\)]+", t0) and re.search(r"\d", t0) and re.search(r"[\+\-\*/]", t0):
        val = _eval_expr(t0)
        if val is not None:
            add(re.sub(r"\s+", "", t0), val, "تعبير حسابي")

    # ترتيب: النسبة المئوية أولاً ثم الباقي
    return out


# ---------------- 2) خوارزمية المنطق ----------------

def logic_facts(text):
    """استنتاجات منطقية بسيطة ومؤكدة (modus ponens / tollens). ترجع [{'rule','conclusion'}]."""
    t = normalize(text)
    out = []

    # إذا P فإن Q  (بعد التطبيع تصير: اذا P فان Q / لو P فQ)
    def _negated(txt, clause):
        if ("ليس " + clause) in txt or (clause + " غير صحيح") in txt or (clause + " خطا") in txt:
            return True
        head = clause.split()[0] if clause.split() else ""
        if head and re.search(re.escape(head) + r"\s+(?:غير|مش|مو|ليست|ليس)", txt):
            return True
        return False

    ms = list(re.finditer(r"(?:اذا|لو)\s+(.+?)\s+(?:فان|ف)\s*(.+?)(?=[،.؛؟?!]|$)", t))
    conds = []
    for m in ms:
        a = re.sub(r"^(?:كان|كانت)\s+", "", m.group(1).strip(" ،."))
        b = m.group(2).strip(" ،.")
        conds.append((a, b))
    rest = t
    for m in reversed(ms):
        rest = rest[:m.start()] + " " + rest[m.end():]
    for a, b in conds:
        if not a or not b:
            continue
        neg_a = _negated(rest, a)
        neg_b = _negated(rest, b)
        if neg_b:
            out.append({"rule": "إذا " + a + " فإن " + b + "، وليس " + b, "conclusion": "ليس " + a})
        elif a in rest and not neg_a and not re.search(r"هل\s+" + re.escape(a), rest):
            out.append({"rule": "إذا " + a + " فإن " + b + "، و" + a, "conclusion": b})

    # إزالة التكرار
    seen, res = set(), []
    for o in out:
        if o["conclusion"] not in seen:
            seen.add(o["conclusion"])
            res.append(o)
    return res


# ---------------- 3) التصنيف والفحص ----------------

def classify(prompt, has_math=False, has_logic=False):
    p = normalize(prompt).lower()
    if has_math:
        return "رياضيات", "المطلوب حساب. استخدم الناتج الدقيق المحسوب."
    if has_logic:
        return "منطق", "المطلوب استنتاج منطقي من المعطيات."
    if any(k in p for k in ("برمجه", "كود", "python", "برنامج", "خطا", "error", "داله", "دالة", "خوارزمي")):
        return "تقني", "اشرح السبب والحل بخطوات قصيرة."
    if any(k in p for k in ("ليش", "لماذا", "سبب", "كيف", "شو الفرق", "الفرق بين", "قارن")):
        return "تفسير", "فسّر بخطوات منطقية قصيرة."
    if any(k in p for k in ("شو اعمل", "ماذا افعل", "تنصحني", "نصيحه", "قرار", "اختار")):
        return "قرار", "قارن الخيارات ثم اقترح الأفضل بسبب واضح."
    if any(k in p for k in ("هلا", "مرحبا", "كيفك", "صباح", "مسا")):
        return "ترحيب", "رد بترحيب قصير واسأل شو بدو يفكر فيه."
    return "سؤال عام", "فكّر بالخطوات ثم أعطِ جواباً قصيراً."


def critique(answer, question, mres, lres):
    issues = []
    a = (answer or "").strip()
    if not a:
        issues.append("الجواب فاضي.")
        return issues
    if a.endswith("؟") or a.endswith("?"):
        issues.append("رد بسؤال بدل جواب.")
    if len(a) > 900:
        issues.append("الجواب طويل — لازم يختصر.")
    for m in mres:
        if m["result"] not in a:
            issues.append("ما ذكر الناتج المحسوب: " + m["result"])
    for l in lres:
        if normalize(l["conclusion"]) not in normalize(a):
            issues.append("ما ذكر الاستنتاج المنطقي: " + l["conclusion"])
    words = a.split()
    if words:
        from collections import Counter
        top, cnt = Counter(words).most_common(1)[0]
        if cnt >= 7 and len(top) > 2:
            issues.append("فيه تكرار زائد.")
    # خلط إجابة إنجليزية بسؤال عربي
    if any("\u0621" <= ch <= "\u064A" for ch in (question or "")):
        eng = len(re.findall(r"[A-Za-z]{3,}", a))
        if eng > 0 and eng / max(1, len(words)) > 0.6:
            issues.append("الجواب إنجليزي أكثر من اللازم.")
    return issues


def _clean_tail(a):
    """إذا الجواب انقطع في نص جملة، ارجع لآخر جملة كاملة."""
    a = (a or "").strip()
    if len(a) > 20 and a[-1] not in ".!؟?:؛)\"":
        ms = list(re.finditer(r"[.!؟?]\s", a))
        if ms and ms[-1].end() > len(a) * 0.4:
            a = a[:ms[-1].end()].strip()
    return a


def split_reasoning(draft):
    """يفصل خطوات النموذج عن الجواب النهائي."""
    d = (draft or "").strip()
    if not d:
        return "", ""
    matches = list(re.finditer(r"(?:الجواب\s*النهائي|الجواب|الخلاص[ةه]|النتيج[ةه]|Answer)\s*[:：]\s*", d))
    if matches:
        m = matches[-1]
        steps = d[:m.start()].strip()
        final = d[m.end():].strip()
        if not final:
            final = steps.splitlines()[-1].strip() if steps else ""
        return steps, final
    lines = [ln.strip() for ln in d.splitlines() if ln.strip()]
    return ("\n".join(lines[:-1]) if len(lines) > 1 else ""), (lines[-1] if lines else "")


# ---------------- 4) الأوزان الخارجية ----------------

class _HFExternal:
    def __init__(self, spec):
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer
        self.tok = AutoTokenizer.from_pretrained(spec, trust_remote_code=True)
        if self.tok.pad_token is None:
            self.tok.pad_token = self.tok.eos_token
        try:
            self.model = AutoModelForCausalLM.from_pretrained(spec, trust_remote_code=True, torch_dtype="auto", device_map="auto")
        except Exception:
            self.model = AutoModelForCausalLM.from_pretrained(spec, trust_remote_code=True, torch_dtype=torch.float32)
            self.model.to("cpu")
        self.model.eval()
        self.label = "HF:" + os.path.basename(str(spec).rstrip("/\\"))

    def generate(self, messages, max_new_tokens=240, temperature=0.4):
        import torch
        text = self.tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        inputs = self.tok(text, return_tensors="pt")
        try:
            dev = next(self.model.parameters()).device
            inputs = {k: v.to(dev) for k, v in inputs.items()}
        except Exception:
            pass
        with torch.no_grad():
            out = self.model.generate(**inputs, max_new_tokens=max_new_tokens,
                                      temperature=max(0.05, temperature),
                                      top_p=0.9, do_sample=temperature > 0.05)
        return self.tok.decode(out[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True).strip()


class _GGUFExternal:
    def __init__(self, path):
        from llama_cpp import Llama
        self.llm = Llama(model_path=path, n_ctx=4096,
                         n_threads=max(2, (os.cpu_count() or 4) - 1), verbose=False)
        self.label = "GGUF:" + os.path.basename(path)

    def generate(self, messages, max_new_tokens=240, temperature=0.4):
        r = self.llm.create_chat_completion(messages=messages, max_tokens=max_new_tokens,
                                            temperature=max(0.05, temperature), top_p=0.9)
        return (r["choices"][0]["message"]["content"] or "").strip()


class _OpenAIExternal:
    def __init__(self, url, model="default", api_key=None):
        self.url = url.rstrip("/")
        if not self.url.endswith("/chat/completions"):
            if not self.url.endswith("/v1"):
                self.url += "/v1"
            self.url += "/chat/completions"
        self.model = model
        self.api_key = api_key
        self.label = "API:" + self.model

    def generate(self, messages, max_new_tokens=240, temperature=0.4):
        import urllib.request
        body = json.dumps({
            "model": self.model, "messages": messages,
            "max_tokens": max_new_tokens, "temperature": max(0.05, temperature), "stream": False,
        }).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        req = urllib.request.Request(self.url, data=body, headers=headers)
        with urllib.request.urlopen(req, timeout=900) as r:
            d = json.loads(r.read().decode("utf-8"))
        return (d["choices"][0]["message"]["content"] or "").strip()


def make_external(spec):
    """يصنع محرك وزن خارجي حسب المواصفة: رابط API، ملف GGUF، أو مجلد/اسم على HuggingFace."""
    spec = (spec or "").strip()
    if not spec:
        raise ValueError("ما في وزن خارجي محدد.")
    low = spec.lower()
    if low.startswith("http://") or low.startswith("https://"):
        url, _, model = spec.partition("|")
        return _OpenAIExternal(url, model or os.environ.get("NOVA_AK_REMOTE_MODEL", "default"),
                               os.environ.get("NOVA_AK_KEY"))
    if low.endswith(".gguf"):
        if not os.path.isfile(spec):
            raise FileNotFoundError("ملف GGUF غير موجود: " + spec)
        return _GGUFExternal(spec)
    return _HFExternal(spec)


# ---------------- 5) عقل NOVA AK ----------------

SYSTEM_THINK = (
    "أنت NOVA AK، عقل تفكير منطقي. فكّر بخطوات قصيرة ثم أعطِ جواباً نهائياً.\n"
    "الشكل:\nالمعطيات: ...\nالخطوات:\n1) ...\n2) ...\nالفحص: ...\nالجواب النهائي: ...\n"
    "لا تخترع معلومات. إذا ما تعرف قل \"ما بعرف\". الجواب النهائي جملة أو جملتين."
)


class NOVA_AK:
    SYSTEM = SYSTEM_THINK

    def __init__(self, base_path=None):
        self.base_path = base_path or "Qwen/Qwen2.5-0.5B-Instruct"
        self.model = None
        self.tokenizer = None
        self.llm = None
        self.gguf_path = None
        self.load_error = None
        self.external = None
        self.external_spec = None
        self.external_error = None
        self.external_loading = False
        self._gen_lock = threading.Lock()
        self._ext_lock = threading.Lock()

    # ---- الحالة ----
    @property
    def base_ready(self):
        return self.llm is not None or (self.model is not None and self.tokenizer is not None)

    @property
    def external_ready(self):
        return self.external is not None

    def status(self):
        with self._ext_lock:
            ex = self.external
        return {
            "name": "NOVA AK",
            "mode": "thinking",
            "base_model": "NOVA AK" + (" (GGUF)" if self.llm is not None else ""),
            "ready": self.base_ready,
            "error": self.load_error,
            "external": self.external_spec,
            "external_ready": ex is not None,
            "external_label": getattr(ex, "label", None) if ex is not None else None,
            "external_loading": self.external_loading,
            "external_error": self.external_error,
        }

    # ---- تحميل وزن Qwen2.5-0.5B ----
    def gguf_candidates(self):
        """يدوّر GGUF في: NOVA_GGUF، مجلد models جنب التطبيق (فلاشة/جهاز ثاني)،
        مجلد models على أي قرص، وأخيراً مجلد التنزيلات."""
        out = []
        env = os.environ.get("NOVA_GGUF", "").strip()
        if env:
            out.append(env)
        here = os.path.dirname(os.path.abspath(__file__))
        roots = [here, os.path.dirname(here)] + [d + ":\\" for d in "CDEFGHIJKLMNOPQRSTUVWXYZ"]
        for r in roots:
            for sub in ("", "models", "model", "NOVA models"):
                d = r if sub == "" else os.path.join(r, sub)
                try:
                    if os.path.isdir(d):
                        for f in sorted(os.listdir(d)):
                            if f.lower().endswith(".gguf"):
                                out.append(os.path.join(d, f))
                except Exception:
                    pass
        seen, res = set(), []
        for p in out:
            k = os.path.normcase(os.path.abspath(p))
            if k not in seen:
                seen.add(k)
                res.append(p)
        return res

    def load_base(self):
        if self.llm is not None or self.model is not None or self.tokenizer is not None:
            return
        try:
            # 1) GGUF عبر llama.cpp — أسرع بكتير على CPU
            for g in self.gguf_candidates():
                if g and os.path.isfile(g) and os.path.getsize(g) > 100_000_000:
                    try:
                        from llama_cpp import Llama
                        self.llm = Llama(model_path=g, n_ctx=4096,
                                         n_threads=max(2, os.cpu_count() or 4), verbose=False)
                        self.gguf_path = g
                        print("NOVA AK: GGUF loaded (llama.cpp):", g, flush=True)
                        return
                    except Exception as ge:
                        print("NOVA AK: GGUF load failed:", ge, flush=True)
            if self.llm is None:
                print("NOVA AK: No GGUF weight loaded. Put a .gguf file in a 'models' folder beside the app, or set NOVA_GGUF.", flush=True)
            # 2) احتياط: transformers fp32
            import torch
            from transformers import AutoModelForCausalLM, AutoTokenizer
            torch.set_num_threads(os.cpu_count() or 4)
            print("NOVA AK: loading base Qwen2.5-0.5B from", self.base_path, flush=True)
            self.tokenizer = AutoTokenizer.from_pretrained(self.base_path, trust_remote_code=True)
            if self.tokenizer.pad_token is None:
                self.tokenizer.pad_token = self.tokenizer.eos_token
            self.model = AutoModelForCausalLM.from_pretrained(
                self.base_path, trust_remote_code=True, dtype=torch.float32)
            self.model.to("cpu")
            self.model.eval()
            print("NOVA AK: base model ready.", flush=True)
        except Exception as e:
            self.load_error = str(e)
            print("NOVA AK: base load failed:", self.load_error, flush=True)

    # ---- توصيل وزن خارجي ----
    def attach_async(self, spec):
        spec = (spec or "").strip()
        self.detach()
        if not spec:
            return
        with self._ext_lock:
            self.external_spec = spec
            self.external_loading = True
            self.external_error = None
        threading.Thread(target=self._load_external, args=(spec,), daemon=True).start()

    def _load_external(self, spec):
        try:
            ex = make_external(spec)
            with self._ext_lock:
                if self.external_spec == spec:
                    self.external = ex
                    self.external_error = None
            print("NOVA AK: external weight ready:", spec, flush=True)
        except Exception as e:
            with self._ext_lock:
                if self.external_spec == spec:
                    self.external_error = str(e)
                    self.external = None
            print("NOVA AK: external load failed:", e, flush=True)
        finally:
            with self._ext_lock:
                if self.external_spec == spec:
                    self.external_loading = False

    def detach(self):
        with self._ext_lock:
            self.external = None
            self.external_spec = None
            self.external_error = None
            self.external_loading = False

    # ---- التوليد ----
    def _gen_base(self, messages, max_new_tokens=240, temperature=0.4):
        with self._gen_lock:
            if self.llm is not None:
                r = self.llm.create_chat_completion(messages=messages, max_tokens=max_new_tokens,
                                                    temperature=max(0.05, temperature), top_p=0.9,
                                                    stop=["\n\n", "###", "Question:"])
                return (r["choices"][0]["message"]["content"] or "").strip()
        import torch
        text = self.tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        inputs = self.tokenizer(text, return_tensors="pt")
        with self._gen_lock:
            with torch.inference_mode():
                out = self.model.generate(**inputs, max_new_tokens=max_new_tokens,
                                          temperature=max(0.05, temperature),
                                          top_p=0.9, do_sample=temperature > 0.05)
        return self.tokenizer.decode(out[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True).strip()

    def _generate(self, messages, max_new_tokens=240, temperature=0.4):
        with self._ext_lock:
            ex = self.external
        if ex is not None:
            return ex.generate(messages, max_new_tokens, temperature), getattr(ex, "label", "external")
        if self.base_ready:
            label = "NOVA AK (GGUF)" if self.llm is not None else "NOVA AK"
            return self._gen_base(messages, max_new_tokens, temperature), label
        return "", "none"

    # ---- التفكير ----
    @staticmethod
    def _math_answer(mres):
        return "، ".join(f"{m['expr']} = {m['result']}" for m in mres)

    def think(self, prompt, mode="auto"):
        prompt = (prompt or "").strip()
        if not prompt:
            return {"error": "اكتب سؤال."}
        mode = (mode or "auto").strip().lower()
        jfacts = _jordan.facts(prompt) if _jordan else []
        if mode == "auto":
            mode = _jordan.intent(prompt) if _jordan else "chat"
            if mode in ("city", "food", "dialect"):
                mode = "landmark"

        # مسار فوري: ترحيب أردني
        if mode == "greeting":
            ans = (_jordan.GREETINGS[0] if _jordan else "هلا وسهولت!") + " بخاطرك، شو بقدر أساعدك؟"
            steps = [
                {"title": "الفهم", "text": "السؤال: " + prompt[:200]},
                {"title": "التصنيف", "text": "ترحيب — تحية أردنية"},
                {"title": "Jordan knowledge", "text": ans},
                {"title": "الخلاصة", "text": ans},
            ]
            return {"answer": ans, "steps": steps, "confidence": 0.95, "issues": [],
                    "kind": "ترحيب", "used": "Jordan (فوري)"}

        # مسار فوري: معالم/معلومات أردنية
        if mode == "landmark" and jfacts:
            ans = "\n".join(jfacts)
            steps = [
                {"title": "الفهم", "text": "السؤال: " + prompt[:200]},
                {"title": "التصنيف", "text": "معالم/معلومات أردنية"},
                {"title": "Jordan knowledge", "text": ans},
                {"title": "الخلاصة", "text": ans},
            ]
            return {"answer": ans, "steps": steps, "confidence": 0.93, "issues": [],
                    "kind": "معالم", "used": "Jordan (فوري)"}

        # مسار فوري: نكتة
        if mode == "joke" and jfacts:
            ans = "\n".join(jfacts)
            steps = [
                {"title": "الفهم", "text": "السؤال: " + prompt[:200]},
                {"title": "التصنيف", "text": "نكتة أردنية"},
                {"title": "Jordan knowledge", "text": ans},
                {"title": "الخلاصة", "text": ans},
            ]
            return {"answer": ans, "steps": steps, "confidence": 0.9, "issues": [],
                    "kind": "نكتة", "used": "Jordan (فوري)"}

        mres = math_facts(prompt)
        lres = logic_facts(prompt)
        kind, hint = classify(prompt, bool(mres), bool(lres))

        steps = [
            {"title": "الفهم", "text": "السؤال: " + prompt[:200]},
            {"title": "التصنيف", "text": kind + " — " + hint},
        ]
        for m in mres:
            steps.append({"title": "حساب دقيق", "text": m["how"] + "  (" + m["desc"] + ")"})
        for l in lres:
            steps.append({"title": "استنتاج منطقي", "text": l["rule"] + "  ⟹  " + l["conclusion"]})
        if jfacts:
            steps.append({"title": "Jordan knowledge", "text": "\n".join(jfacts)})


        words = re.findall(r"[\u0621-\u064a]+|\S+", prompt)

        # مسار سريع فوري: الرياضيات تنحل بالخوارزمية بدون نموذج
        if mres and len(words) <= 18:
            answer = self._math_answer(mres)
            if lres:
                answer += "؛ " + "، ".join(l["conclusion"] for l in lres)
            steps.append({"title": "الفحص", "text": "حساب بالنموذج؟ لا — الخوارزمية حلت مباشرة."})
            steps.append({"title": "الخلاصة", "text": answer})
            return {"answer": answer, "steps": steps, "confidence": 0.92, "issues": [],
                    "kind": kind, "used": "algorithm (فوري)"}

        # مسار سريع فوري: المنطق ينحل بالخوارزمية بدون نموذج
        if lres and len(words) <= 20:
            answer = "، ".join(l["conclusion"] for l in lres)
            answer += " (لأنه: " + lres[0]["rule"] + ")"
            steps.append({"title": "الفحص", "text": "استنتاج بالنموذج؟ لا — الخوارزمية استنتجت مباشرة."})
            steps.append({"title": "الخلاصة", "text": answer})
            return {"answer": answer, "steps": steps, "confidence": 0.9, "issues": [],
                    "kind": kind, "used": "algorithm (فوري)"}

        facts_note = ""
        if jfacts:
            facts_note += "\nمعلومات أردنية مؤكدة (استخدمها): " + "\n".join(jfacts)
        if mres:
            facts_note += "\nنتائج محسوبة بدقة (استخدمها حرفياً): " + self._math_answer(mres)
        if lres:
            facts_note += "\nاستنتاجات منطقية مؤكدة: " + "، ".join(l["conclusion"] for l in lres)

        gen_ready = self.external_ready or self.base_ready
        system = self.SYSTEM
        if _jordan:
            system = _jordan.mode_prompt(mode) + "\n" + self.SYSTEM
        draft, used = "", "algorithm"
        if gen_ready:
            msgs = [{"role": "system", "content": system},
                    {"role": "user", "content": prompt + facts_note}]
            try:
                draft, used = self._generate(msgs, 60, 0.3)
            except Exception as e:
                steps.append({"title": "تنبيه", "text": "فشل التوليد: " + str(e)[:140]})

        answer = ""
        if draft:
            model_steps, final = split_reasoning(draft)
            if model_steps:
                steps.append({"title": "خطوات النموذج", "text": model_steps[:500]})
            answer = final or draft

        # فرض الحقائق المحسوبة (الحساب والمنطق أدق من النموذج)
        if mres and not all(m["result"] in answer for m in mres):
            exact = self._math_answer(mres)
            keep = answer and len(answer) <= 120 and "ما بعرف" not in answer and "؟" not in answer and "?" not in answer
            answer = exact + ((" — " + answer) if keep else "")
        if lres and not any(normalize(l["conclusion"]) in normalize(answer) for l in lres):
            answer = "، ".join(l["conclusion"] for l in lres)

        answer = _clean_tail(answer)
        issues = critique(answer, prompt, mres, lres)

        # إعادة محاولة واحدة فقط إذا الرد فاضي/سؤال
        if gen_ready and ("الجواب فاضي." in issues or "رد بسؤال بدل جواب." in issues):
            try:
                msgs = [{"role": "system", "content": system},
                        {"role": "user", "content": prompt + facts_note +
                         "\nأعطِ جواباً مباشراً الآن بصيغة: الجواب النهائي: ..."}]
                draft2, used = self._generate(msgs, 60, 0.2)
                _, final2 = split_reasoning(draft2)
                if final2:
                    answer = final2
                    issues = critique(answer, prompt, mres, lres)
            except Exception:
                pass

        if not answer:
            answer = "ما بعرف."
            issues.append("ما في رد من النموذج — تأكد إن الوزن جاهز.")

        steps.append({"title": "الفحص",
                      "text": "؛ ".join(issues) if issues else "الجواب متسق مع المعطيات وما فيه تناقض."})
        steps.append({"title": "الخلاصة", "text": answer})

        conf = 0.5 + (0.3 if (mres or lres) else 0.0) + (0.05 if not issues else -0.15 * len(issues))
        conf = round(max(0.1, min(0.95, conf)), 2)

        return {
            "answer": answer,
            "steps": steps,
            "confidence": conf,
            "issues": issues,
            "kind": kind,
            "used": used if draft else "algorithm",
        }
