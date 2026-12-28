# -*- coding: utf-8 -*-
"""NOVA AK — خادم عقل التفكير (port 8767)."""
import json, http.server, socketserver, os, threading, sys

BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:
    sys.path.insert(0, BASE)
import nova_ak

PORT = int(os.environ.get("NOVA_AK_PORT", "8767"))


def _find_base():
    roots = [BASE, os.path.dirname(BASE)] + [d + ":\\" for d in "CDEFGHIJKLMNOPQRSTUVWXYZ"]
    for r in roots:
        for sub in ("model", "models"):
            d = os.path.join(r, sub)
            try:
                w = os.path.join(d, "model.safetensors")
                if os.path.isfile(w) and os.path.getsize(w) > 900_000_000 and os.path.isfile(os.path.join(d, "config.json")):
                    return d
            except Exception:
                pass
    # بحث محدود داخل قرص التطبيق (عمق 2)
    try:
        app_drive = os.path.splitdrive(BASE)[0] + "\\"
        for root, dirs, files in os.walk(app_drive):
            depth = root[len(app_drive):].count(os.sep)
            if depth > 2:
                dirs[:] = []
                continue
            if "config.json" in files and any(f.endswith((".safetensors", ".bin")) for f in files):
                try:
                    sz = os.path.getsize(os.path.join(root, "model.safetensors"))
                except Exception:
                    sz = 0
                if sz > 900_000_000:
                    return root
    except Exception:
        pass
    return "Qwen/Qwen2.5-0.5B-Instruct"


AK = nova_ak.NOVA_AK(_find_base())
GEN_LOCK = threading.Lock()
threading.Thread(target=AK.load_base, daemon=True).start()

# وزن خارجي من البيئة أو من external.json
_ext = os.environ.get("NOVA_AK_EXTERNAL", "").strip()
if not _ext:
    try:
        _ext = (json.load(open(os.path.join(BASE, "external.json"), encoding="utf-8")).get("model") or "").strip()
    except Exception:
        _ext = ""
if _ext:
    AK.attach_async(_ext)


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=BASE, **kw)

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/status":
            self._json(AK.status())
            return
        super().do_GET()

    def do_POST(self):
        if self.path in ("/api/think", "/api/attach", "/api/detach"):
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length).decode("utf-8") if length else "{}"
            try:
                data = json.loads(raw or "{}")
            except Exception:
                data = {}
            if self.path == "/api/attach":
                spec = (data.get("model") or "").strip()
                if spec:
                    AK.attach_async(spec)
                    self._json({"ok": True, "loading": True, "external": spec})
                else:
                    AK.detach()
                    self._json({"ok": True, "external": None})
                return
            if self.path == "/api/detach":
                AK.detach()
                self._json({"ok": True, "external": None})
                return
            prompt = (data.get("prompt") or "").strip()
            mode = (data.get("mode") or "auto").strip().lower()
            if not prompt:
                self._json({"error": "اكتب سؤال."}, 400)
                return
            if not (AK.base_ready or AK.external_ready):
                if AK.load_error:
                    self._json({"error": AK.load_error}, 503)
                else:
                    self._json({"error": "النموذج لسه يحمّل..."}, 503)
                return
            try:
                with GEN_LOCK:
                    result = AK.think(prompt, mode=mode)
            except Exception as e:
                result = {"error": str(e)}
            code = 200 if "error" not in result else 500
            self._json(result, code)
            return
        self.send_response(404)
        self.end_headers()

    def log_message(self, *a):
        pass


class ThreadedServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    daemon_threads = True
    allow_reuse_address = True


with ThreadedServer(("127.0.0.1", PORT), Handler) as httpd:
    print(f"NOVA AK server: http://127.0.0.1:{PORT}", flush=True)
    httpd.serve_forever()
