"""GöyAlma Image local app server (standard library only).

Serves the interface and a small JSON API on 127.0.0.1 for the desktop shell (WKWebView on macOS,
an Edge app window on Windows). Every API call carries a per-launch random token, and the Host header
must be the loopback address, so web pages in a browser cannot drive it. Images are made by the bundled
stable-diffusion.cpp engine (see engine.py), which runs as a private child process.
"""
import argparse
import base64
import json
import mimetypes
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))
import setup_runtime as rt  # noqa: E402
from engine import Engine, EngineError, Cancelled  # noqa: E402

VERSION = rt.MANIFEST["version"]
UI_DIR = APP_DIR / "ui"
ITEM_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{6}(?:-[0-9]+)?$")
MAX_PROMPT = rt.MANIFEST["generation"]["max_prompt_chars"]
STEPS = rt.MANIFEST["generation"]["steps"]

# quality modes: target image area in megapixels (the aspect ratio decides the sides)
MODES = {"high": 1.05, "normal": 0.59, "fast": 0.26}
MODE_ORDER = ("high", "normal", "fast")
ASPECTS = {"1:1": (1, 1), "4:3": (4, 3), "3:4": (3, 4), "3:2": (3, 2), "2:3": (2, 3), "16:9": (16, 9), "9:16": (9, 16)}
COMFORT_SECONDS = 75        # a mode is recommended when one image takes at most about this long
DEFAULT_SEC_PER_MP = {"metal": 90.0, "vulkan": 70.0, "cpu": 900.0}  # rough figures before the first measurement
DEFAULT_SETTINGS = {"quality": "normal", "aspect": "1:1", "count": 1, "seed": -1, "draft": "", "engine_variant": ""}
PERF_VERSION = 2
MP_EXP = 1.2
LOAD_GUESS = 10.0           # seconds the first image of a session spends loading the model                # time grows a little faster than the pixel count (attention); measured on M4 Pro

WELCOME_PROMPT = ("A glossy blue apple with a small pale blue leaf standing on a dark navy studio table, "
                  "soft rim light, premium product photograph, shallow depth of field, ultra detailed")


def sides(mode, aspect):
    mp = MODES[mode] * 1_000_000
    a, b = ASPECTS[aspect]
    w = (mp * a / b) ** 0.5
    h = w * b / a
    return int(round(w / 16)) * 16, int(round(h / 16)) * 16


def log(msg):
    try:
        with open(rt.logs_dir() / "app.log", "a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")
    except Exception:
        pass


def read_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return default


def write_json(path, value):
    path = Path(path)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


class ItemGone(ValueError):
    pass


# ---------------------------------------------------------------- speed measurement
class Perf:
    """Seconds of engine work for one megapixel (8 steps + decode), measured on this computer;
    an image of A megapixels takes about sec_per_mp * A ** MP_EXP."""

    def __init__(self):
        self.path = rt.data_dir() / "perf.json"
        self.data = read_json(self.path, {})

    def key(self, hw):
        return f"{hw['accelerator']}|{hw.get('gpu', '')}|{rt.installed_package() or hw['package']}"

    def valid(self, hw):
        return self.data.get("version") == PERF_VERSION and self.data.get("key") == self.key(hw) and \
            self.data.get("sec_per_mp", 0) > 0

    def sec_per_mp(self, hw):
        if self.valid(hw):
            return self.data["sec_per_mp"]
        return DEFAULT_SEC_PER_MP.get(hw["accelerator"], 60.0)

    def load_seconds(self, hw):
        return self.data.get("load_seconds", LOAD_GUESS) if self.valid(hw) else LOAD_GUESS

    def estimate(self, mode, aspect, hw, loaded):
        w, h = sides(mode, aspect)
        return (0 if loaded else self.load_seconds(hw)) + 3.0 + self.sec_per_mp(hw) * (w * h / 1e6) ** MP_EXP

    def observe(self, hw, mp, seconds, load_seconds=None):
        if mp <= 0 or seconds <= 0:
            return
        value = max(0.5, (seconds - 3.0) / mp ** MP_EXP)
        if self.valid(hw):
            value = self.data["sec_per_mp"] * 0.6 + value * 0.4
        self.data.update({"version": PERF_VERSION, "key": self.key(hw), "sec_per_mp": round(value, 3),
                          "updated": datetime.now().isoformat(timespec="seconds")})
        if load_seconds:
            self.data["load_seconds"] = round(load_seconds, 1)
        write_json(self.path, self.data)

    def recommend(self, hw):
        if hw.get("low_ram"):
            return "fast"
        for mode in MODE_ORDER:
            if self.estimate(mode, "1:1", hw, True) <= COMFORT_SECONDS:
                return mode
        return "fast"

    def public(self, hw, loaded):
        return {"measured": self.valid(hw), "estimates": {m: {a: round(self.estimate(m, a, hw, loaded)) for a in ASPECTS}
                                                         for m in MODES},
                "recommended": self.recommend(hw)}


# ---------------------------------------------------------------- application
class App:
    def __init__(self, platform_name):
        self.platform = platform_name
        self.token = secrets.token_urlsafe(24)
        self.settings_path = rt.data_dir() / "settings.json"
        self.settings = dict(DEFAULT_SETTINGS, **read_json(self.settings_path, {}))
        if self.settings.get("quality") not in MODES:
            self.settings["quality"] = "normal"
        if self.settings.get("aspect") not in ASPECTS:
            self.settings["aspect"] = "1:1"
        self.engine = Engine(log, self.settings)
        self.loaded = False                       # the model is in memory (first image of a session loads it)
        self.setup = rt.Setup(warmup=self._warmup)
        self.perf = Perf()
        self.welcome = {"state": "idle", "acknowledged": True}
        self.job = None
        self.job_lock = threading.Lock()
        self.preview = None                       # PNG bytes of the live preview
        self.last_ping = None
        self.started = time.time()
        self.update = None
        self.history_cache = (None, None)
        threading.Thread(target=self._check_update, daemon=True).start()

    def save(self):
        write_json(self.settings_path, self.settings)

    # ------------------------------------------------------------ first image (setup step)
    def _warmup(self, progress):
        hw = rt.hardware()
        w, h = sides("fast", "1:1")
        t0 = time.time()
        marks = {}

        def on_progress(index, count, prog, png):
            stage = prog.get("stage", "")
            if stage and stage not in marks:
                marks[stage] = time.time()
            if stage in ("preparing", "loading", "waiting", "queued", ""):
                progress("Model yaddaşa yüklənir… (bir neçə dəqiqə çəkə bilər)", 0.15)
            elif stage == "conditioning":
                progress("Mətn başa düşülür…", 0.35)
            elif stage == "sampling":
                done, total = prog.get("completed") or 0, prog.get("total") or STEPS
                progress(f"İlk şəkil çəkilir · addım {done}/{total}", 0.35 + 0.55 * done / max(total, 1))
            else:
                progress("Şəkil tamamlanır…", 0.92)
            if png:
                self.preview = base64.b64decode(png)
        self.engine.cancel_flag.clear()
        try:
            images = self.engine.generate({"prompt": WELCOME_PROMPT, "width": w, "height": h, "seed": 20261213,
                                           "count": 1}, on_progress)
        except Cancelled:
            raise rt.Cancelled()
        except EngineError as exc:
            raise RuntimeError(f"Şəkil mühərriki işə düşmədi: {exc}")
        total = time.time() - t0
        # the first image also loads the model; about LOAD_GUESS seconds of it are loading, the rest is work
        self.perf.observe(hw, w * h / 1e6, max(1.0, total - LOAD_GUESS), load_seconds=LOAD_GUESS)
        self.loaded = True
        folder = rt.data_dir() / "welcome"
        folder.mkdir(exist_ok=True)
        (folder / "image.png").write_bytes(images[0][0])
        rec = self.perf.recommend(hw)
        self.settings["quality"] = rec
        self.settings["engine_variant"] = self.engine.variant
        self.save()
        self.welcome = {"state": "done", "acknowledged": False, "recommended": rec, "seconds": round(total, 1)}
        self.preview = None
        log(f"first image {total:.1f}s variant={self.engine.variant} recommended={rec}")

    # ------------------------------------------------------------ state
    def state(self):
        hw = rt.hardware()
        ready = rt.is_ready()
        with self.job_lock:
            job = dict(self.job) if self.job else None
        if job and job.get("eta_until"):
            job["eta_seconds"] = max(0, int(job["eta_until"] - time.time()))
        pkg = rt.installed_package()
        return {"version": VERSION, "platform": self.platform, "ready": ready, "hardware": hw,
                "package": rt.MANIFEST["packages"][pkg]["label"] if pkg else "",
                "engine": {"variant": self.engine.variant, "running": self.engine.running(), "loaded": self.loaded},
                "setup": self.setup.snapshot(), "job": job, "settings": self.settings,
                "perf": self.perf.public(hw, self.loaded), "welcome": self.welcome, "update": self.update,
                "history_rev": self.history_rev(), "output_dir": str(rt.output_dir()),
                "modes": {m: {"sides": {a: sides(m, a) for a in ASPECTS}} for m in MODES},
                "aspects": list(ASPECTS), "max_prompt": MAX_PROMPT}

    def _check_update(self):
        url = rt.MANIFEST.get("update_url")
        if not url:
            return
        try:
            req = urllib.request.Request(url, headers={"User-Agent": f"GoyAlmaImage/{VERSION}"})
            with urllib.request.urlopen(req, timeout=10) as r:
                info = json.loads(r.read(65536).decode("utf-8"))
            latest = str(info.get("version", ""))
            if latest and tuple(int(x) for x in re.findall(r"\d+", latest)[:3]) > tuple(int(x) for x in VERSION.split(".")):
                page = str(info.get("url") or rt.MANIFEST.get("website"))
                if page.startswith("https://"):
                    self.update = {"version": latest, "url": page, "notes": str(info.get("notes", ""))[:400]}
        except Exception:
            pass

    # ------------------------------------------------------------ history
    def history_rev(self):
        root = rt.output_dir()
        try:
            names = sorted(p.name for p in root.iterdir() if ITEM_RE.match(p.name))
            stamp = max((root / n).stat().st_mtime for n in names) if names else 0
        except OSError:
            names, stamp = [], 0
        return f"{len(names)}-{names[-1] if names else ''}-{stamp:.0f}"

    def items(self):
        out = []
        root = rt.output_dir()
        for folder in sorted(root.iterdir(), reverse=True) if root.exists() else []:
            if not folder.is_dir() or not ITEM_RE.match(folder.name):
                continue
            info = read_json(folder / "info.json", {})
            images = sorted(p.name for p in folder.glob("image-*.png"))
            if not images:
                continue
            out.append({"id": folder.name, "prompt": info.get("prompt", ""), "images": images,
                        "width": info.get("width"), "height": info.get("height"), "seeds": info.get("seeds", []),
                        "mode": info.get("mode", ""), "aspect": info.get("aspect", ""),
                        "seconds": info.get("seconds"), "created": info.get("created", folder.name)})
        return out

    def item_folder(self, item):
        if not isinstance(item, str) or not ITEM_RE.match(item):
            raise ValueError("Yanlış element")
        folder = rt.output_dir() / item
        if not folder.is_dir():
            raise ItemGone("Bu şəkil artıq kompüterdə yoxdur. Siyahı yeniləndi.")
        return folder

    def image_path(self, item, name):
        folder = self.item_folder(item)
        if not re.match(r"^image-[0-9]{1,2}\.png$", name or ""):
            raise ValueError("Yanlış fayl")
        path = folder / name
        if not path.is_file():
            raise ItemGone("Bu şəkil artıq kompüterdə yoxdur. Siyahı yeniləndi.")
        return path

    # ------------------------------------------------------------ generation
    def generate(self, body):
        if not rt.is_ready():
            raise ValueError("Proqram hələ hazır deyil.")
        prompt = " ".join(str(body.get("prompt", "")).split())
        if len(prompt) < 3:
            raise ValueError("Şəkli bir neçə sözlə təsvir edin.")
        if len(prompt) > MAX_PROMPT:
            raise ValueError(f"Təsvir çox uzundur (ən çoxu {MAX_PROMPT} simvol).")
        mode = body.get("quality") if body.get("quality") in MODES else self.settings["quality"]
        aspect = body.get("aspect") if body.get("aspect") in ASPECTS else self.settings["aspect"]
        try:
            count = max(1, min(4, int(body.get("count", 1))))
            seed = int(body.get("seed", -1))
        except (TypeError, ValueError):
            raise ValueError("Yanlış parametr")
        seed = seed if 0 <= seed < 2 ** 31 - 1 else -1
        w, h = sides(mode, aspect)
        with self.job_lock:
            if self.job and self.job["status"] == "running":
                raise ValueError("Bir şəkil artıq çəkilir.")
            stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
            folder_name, n = stamp, 1
            while (rt.output_dir() / folder_name).exists():
                n += 1
                folder_name = f"{stamp}-{n}"
            hw = rt.hardware()
            per_image = self.perf.estimate(mode, aspect, hw, True)
            eta = per_image * count + (0 if self.loaded else self.perf.load_seconds(hw))
            self.job = {"id": folder_name, "status": "running", "stage": "Hazırlanır…", "progress": 0.0,
                        "index": 0, "count": count, "eta_until": time.time() + eta, "started": time.time(),
                        "preview_rev": 0, "error": "", "width": w, "height": h, "images": []}
            self.preview = None
        params = {"prompt": prompt, "width": w, "height": h, "seed": seed, "count": count}
        meta = {"prompt": prompt, "mode": mode, "aspect": aspect, "width": w, "height": h, "count": count}
        self.engine.cancel_flag.clear()
        threading.Thread(target=self._run_job, args=(folder_name, params, meta, per_image), daemon=True).start()
        return folder_name

    def _job_set(self, **kw):
        with self.job_lock:
            if self.job:
                self.job.update(kw)

    def _run_job(self, folder_name, params, meta, per_image):
        hw = rt.hardware()
        t0 = time.time()
        marks = {}
        folder = rt.output_dir() / folder_name
        count = params["count"]
        saved = []

        def on_progress(index, total_images, prog, png):
            stage = prog.get("stage", "")
            key = (index, stage)
            if stage and key not in marks:
                marks[key] = time.time()
            done, total = prog.get("completed") or 0, prog.get("total") or STEPS
            if stage in ("preparing", "loading", "waiting", "queued", ""):
                text, frac = ("Model yaddaşa yüklənir…" if not self.loaded else "Təsvir başa düşülür…"), 0.04
            elif stage == "conditioning":
                text, frac = "Təsvir başa düşülür…", 0.08
            elif stage == "sampling":
                text, frac = f"Şəkil çəkilir · addım {done}/{total}", 0.1 + 0.8 * done / max(total, 1)
            elif stage in ("vae_decode", "encoding"):
                text, frac = "Şəkil tamamlanır…", 0.93
            else:
                text, frac = "İşlənir…", 0.5
            if count > 1:
                text = f"{index + 1}/{count} · {text}"
            update = {"stage": text, "progress": round((index + frac) / count, 4), "index": index}
            if stage == "sampling" and done:
                # live estimate from the measured pace of this image
                started = marks.get((index, "sampling"), time.time())
                per_step = (time.time() - started) / max(done, 1)
                left_this = per_step * (total - done) + 2.0
                update["eta_until"] = time.time() + left_this + per_image * (count - index - 1)
            if png:
                self.preview = base64.b64decode(png)
                with self.job_lock:
                    if self.job:
                        self.job["preview_rev"] += 1
            self._job_set(**update)

        def on_image(png, seed, index):
            folder.mkdir(parents=True, exist_ok=True)
            name = f"image-{index + 1}.png"
            (folder / name).write_bytes(png)
            saved.append({"name": name, "seed": seed})
            write_json(folder / "info.json", dict(meta, seeds=[s["seed"] for s in saved],
                                                  created=datetime.now().isoformat(timespec="seconds"),
                                                  seconds=round(time.time() - t0, 1), version=VERSION))
            with self.job_lock:
                if self.job:
                    self.job["images"] = [s["name"] for s in saved]
        try:
            was_loaded = self.loaded
            results = []
            for index in range(count):
                seed = params["seed"] if params["seed"] >= 0 else -1
                one = dict(params, count=1, seed=(seed + index) if seed >= 0 else -1)
                start_one = time.time()
                png_seed = self.engine.generate(one, lambda i, c, p, png, k=index: on_progress(k, count, p, png))
                png, used_seed = png_seed[0]
                on_image(png, used_seed, index)
                results.append(used_seed)
                took = time.time() - start_one
                if index == 0 and not was_loaded:
                    took -= self.perf.load_seconds(hw)
                self.perf.observe(hw, params["width"] * params["height"] / 1e6, max(1.0, took))
                self.loaded = True
            if self.engine.variant and self.settings.get("engine_variant") != self.engine.variant:
                self.settings["engine_variant"] = self.engine.variant
                self.save()
            self._job_set(status="done", stage="Hazırdır", progress=1.0, eta_until=None,
                          seconds=round(time.time() - t0, 1))
        except Cancelled:
            self._job_set(status="cancelled", stage="Dayandırıldı", eta_until=None)
            if not saved:
                shutil.rmtree(folder, ignore_errors=True)
        except Exception as exc:
            log(f"job {folder_name} failed: {exc!r}")
            if not saved:
                shutil.rmtree(folder, ignore_errors=True)
            msg = str(exc)
            if "memory" in msg.lower() or "alloc" in msg.lower():
                msg = ("Kompüterin yaddaşı çatmadı. «Sürətli» rejimi və ya daha kiçik şəkil seçin, "
                       "digər proqramları bağlayın.\n\n" + msg)
            self._job_set(status="failed", stage="Xəta", error=msg, eta_until=None)
        finally:
            self.preview = None

    def cancel(self):
        with self.job_lock:
            if self.job and self.job["status"] == "running":
                self.job["stage"] = "Dayandırılır…"
        self.engine.cancel()

    # ------------------------------------------------------------ desktop actions
    def reveal(self, path: Path):
        if rt.IS_MAC:
            subprocess.Popen(["open", "-R", str(path)])
        elif rt.IS_WIN:
            subprocess.Popen(["explorer", "/select,", str(path)], creationflags=rt.NO_WINDOW)

    def open_path(self, path: Path):
        if rt.IS_MAC:
            subprocess.Popen(["open", str(path)])
        elif rt.IS_WIN:
            os.startfile(str(path))  # noqa

    def open_url(self, url):
        if not url.startswith("https://"):
            return
        if rt.IS_MAC:
            subprocess.Popen(["open", url])
        elif rt.IS_WIN:
            os.startfile(url)  # noqa

    def delete_item(self, folder: Path):
        """Permanently remove one history item from disk (not to the Trash), so the space is freed."""
        root = rt.output_dir().resolve()
        if folder.is_symlink():
            folder.unlink()
            return
        target = folder.resolve()
        if target.parent != root or not ITEM_RE.match(target.name):
            raise ValueError("Yanlış element")

        def make_writable(func, path, _exc):
            os.chmod(path, 0o700)
            func(path)

        last = None
        for attempt in range(6):
            try:
                if not target.exists():
                    return
                shutil.rmtree(target, **({"onexc": make_writable} if sys.version_info >= (3, 12) else {"onerror": make_writable}))
                return
            except OSError as ex:
                last = ex
                time.sleep(0.25 * (attempt + 1))
        raise OSError(f"Şəkli silmək alınmadı: {last}")

    def save_settings(self, body):
        for k, v in body.items():
            if k not in DEFAULT_SETTINGS or k == "engine_variant":
                continue
            d = DEFAULT_SETTINGS[k]
            ok = isinstance(v, bool) if isinstance(d, bool) else (isinstance(v, type(d)) and not isinstance(v, bool))
            if ok and k == "quality" and v not in MODES:
                ok = False
            if ok and k == "aspect" and v not in ASPECTS:
                ok = False
            if ok and k == "count" and not 1 <= v <= 4:
                ok = False
            if ok:
                self.settings[k] = v
        self.settings["draft"] = str(self.settings.get("draft", ""))[:MAX_PROMPT]
        self.save()

    def shutdown(self):
        self.setup.cancel()
        self.engine.cancel()
        self.engine.stop()


# ---------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    server_version = "GoyAlmaImage"
    sys_version = ""
    app: App = None
    port = 0

    def log_message(self, fmt, *args):
        pass

    def _host_ok(self):
        host = self.headers.get("Host", "")
        return host in (f"127.0.0.1:{self.port}", f"localhost:{self.port}")

    def _token_ok(self, query):
        token = self.headers.get("X-Token") or (query.get("t") or [""])[0]
        return secrets.compare_digest(token, self.app.token)

    def _send(self, code, body=b"", ctype="application/json; charset=utf-8", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _json(self, value, code=200):
        self._send(code, json.dumps(value, ensure_ascii=False).encode("utf-8"))

    def _error(self, message, code=400):
        self._json({"error": message}, code)

    def _body(self, limit=1 << 20):
        n = int(self.headers.get("Content-Length") or 0)
        if n > limit:
            raise ValueError("Sorğu çox böyükdür.")
        return self.rfile.read(n) if n else b""

    def _static(self, path):
        if path in ("", "/"):
            path = "/index.html"
        target = (UI_DIR / path.lstrip("/")).resolve()
        if UI_DIR.resolve() not in target.parents or not target.is_file():
            return self._send(404, b"not found", "text/plain")
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "image/svg+xml"):
            ctype += "; charset=utf-8"
        csp = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
               "script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self._send(200, target.read_bytes(), ctype, {"Content-Security-Policy": csp})

    def _png(self, data: bytes, download_name=None):
        extra = {}
        if download_name:
            extra["Content-Disposition"] = "attachment; filename*=UTF-8''" + urllib.parse.quote(download_name)
        self._send(200, data, "image/png", extra)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, b"forbidden", "text/plain")
        url = urllib.parse.urlparse(self.path)
        query = urllib.parse.parse_qs(url.query)
        if not url.path.startswith("/api/"):
            return self._static(url.path)
        if not self._token_ok(query):
            return self._error("token", 403)
        app = self.app
        try:
            if url.path == "/api/health":
                return self._json({"ok": True, "version": VERSION})
            if url.path == "/api/state":
                return self._json(app.state())
            if url.path == "/api/history":
                return self._json({"items": app.items()})
            if url.path == "/api/image":
                item = query.get("item", [""])[0]
                name = query.get("name", ["image-1.png"])[0]
                path = app.image_path(item, name)
                dl = f"GoyAlma-Image-{item}-{name.split('-')[1]}" if query.get("download") else None
                return self._png(path.read_bytes(), dl)
            if url.path == "/api/preview":
                data = app.preview
                if not data:
                    return self._error("no preview", 404)
                return self._png(data)
            if url.path == "/api/welcome-image":
                path = rt.data_dir() / "welcome" / "image.png"
                if not path.is_file():
                    return self._error("Fayl tapılmadı", 404)
                return self._png(path.read_bytes())
            return self._error("not found", 404)
        except ItemGone as exc:
            return self._json({"error": str(exc), "gone": True}, 410)
        except ValueError as exc:
            return self._error(str(exc))
        except Exception as exc:
            log(f"GET {url.path} failed: {exc!r}")
            return self._error(f"Xəta: {exc}", 500)

    def do_POST(self):
        if not self._host_ok():
            return self._send(403, b"forbidden", "text/plain")
        url = urllib.parse.urlparse(self.path)
        if not self._token_ok({}):
            return self._error("token", 403)
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self._error("content-type", 415)
        app = self.app
        try:
            raw = self._body()
            body = json.loads(raw.decode("utf-8")) if raw else {}
            if not isinstance(body, dict):
                raise ValueError("Yanlış sorğu")
            if url.path == "/api/ping":
                app.last_ping = time.time()
                return self._json({"ok": True})
            if url.path == "/api/setup/start":
                app.setup.start()
                return self._json({"ok": True})
            if url.path == "/api/setup/cancel":
                app.setup.cancel()
                app.engine.cancel()
                return self._json({"ok": True})
            if url.path == "/api/welcome/ack":
                app.welcome["acknowledged"] = True
                return self._json({"ok": True})
            if url.path == "/api/generate":
                return self._json({"id": app.generate(body)})
            if url.path == "/api/cancel":
                app.cancel()
                return self._json({"ok": True})
            if url.path == "/api/settings":
                app.save_settings(body)
                return self._json({"ok": True})
            if url.path == "/api/reveal":
                item = body.get("item")
                name = body.get("name") or "image-1.png"
                app.reveal(app.image_path(item, name))
                return self._json({"ok": True})
            if url.path == "/api/open-image":
                app.open_path(app.image_path(body.get("item"), body.get("name") or "image-1.png"))
                return self._json({"ok": True})
            if url.path == "/api/open-output":
                app.open_path(rt.output_dir())
                return self._json({"ok": True})
            if url.path == "/api/open-logs":
                app.open_path(rt.logs_dir())
                return self._json({"ok": True})
            if url.path == "/api/open-url":
                app.open_url(str(body.get("url", "")))
                return self._json({"ok": True})
            if url.path == "/api/delete":
                if app.job and app.job.get("status") == "running" and app.job.get("id") == body.get("item"):
                    raise ValueError("Gedən işi silmək olmaz.")
                try:
                    app.delete_item(app.item_folder(body.get("item")))
                except ItemGone:
                    pass
                return self._json({"ok": True})
            if url.path == "/api/quit":
                self._json({"ok": True})
                threading.Thread(target=lambda: (time.sleep(0.2), stop(app)), daemon=True).start()
                return
            return self._error("not found", 404)
        except ItemGone as exc:
            return self._json({"error": str(exc), "gone": True}, 410)
        except ValueError as exc:
            return self._error(str(exc))
        except Exception as exc:
            log(f"POST {url.path} failed: {exc!r}")
            return self._error(f"Xəta: {exc}", 500)


_server = None


def stop(app):
    try:
        app.shutdown()
    finally:
        if _server:
            threading.Thread(target=_server.shutdown, daemon=True).start()


def parent_alive(pid):
    if rt.IS_WIN:
        import ctypes
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(handle)
        return code.value == 259
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def watchdog(app, parent_pid, heartbeat):
    while True:
        time.sleep(2)
        if parent_pid and not parent_alive(parent_pid):
            log("parent gone, exiting")
            return stop(app)
        if heartbeat:
            now = time.time()
            busy = (app.job and app.job.get("status") == "running") or app.setup.state == "running"
            if app.last_ping is None and now - app.started > 180:
                log("no window connected, exiting")
                return stop(app)
            if app.last_ping is not None and now - app.last_ping > (30 if not busy else 45):
                log("window closed, exiting")
                return stop(app)


def serve(platform_name, port=0, parent_pid=0, heartbeat=False, on_ready=None):
    """Start the server; blocks until shutdown. on_ready(port, token) is called once listening."""
    global _server
    app = App(platform_name)
    Handler.app = app
    _server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    _server.daemon_threads = True
    Handler.port = _server.server_address[1]
    write_json(rt.data_dir() / "instance.json", {"port": Handler.port, "token": app.token, "pid": os.getpid()})
    log(f"GöyAlma Image {VERSION} listening on {Handler.port} ({platform_name})")
    if parent_pid or heartbeat:
        threading.Thread(target=watchdog, args=(app, parent_pid, heartbeat), daemon=True).start()
    if on_ready:
        on_ready(Handler.port, app.token)
    try:
        _server.serve_forever(poll_interval=0.5)
    finally:
        app.shutdown()
        try:
            inst = read_json(rt.data_dir() / "instance.json", {})
            if inst.get("pid") == os.getpid():
                (rt.data_dir() / "instance.json").unlink(missing_ok=True)
        except Exception:
            pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--platform", default="mac" if rt.IS_MAC else "win" if rt.IS_WIN else "other")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--parent-pid", type=int, default=0)
    ap.add_argument("--heartbeat", action="store_true")
    a = ap.parse_args()

    def ready(port, token):
        print(f"READY {port} {token}", flush=True)
    serve(a.platform, a.port, a.parent_pid, a.heartbeat, ready)


if __name__ == "__main__":
    main()
