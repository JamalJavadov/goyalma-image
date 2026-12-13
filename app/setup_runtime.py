"""First-run setup and machine facts for GöyAlma Image (standard library only).

The image engine (stable-diffusion.cpp) ships inside the app. On first launch the app downloads the
Z-Image-Turbo model package that suits the computer (≈6.7 or ≈8.9 GB) from Hugging Face into the
per-user data folder: resumable, every file checked by size and SHA-256. Then it makes a first image
to load the model and measure the computer's speed.
"""
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
MANIFEST = json.loads((APP_DIR / "manifest.json").read_text(encoding="utf-8"))
IS_WIN = os.name == "nt"
IS_MAC = sys.platform == "darwin"
NO_WINDOW = 0x08000000 if IS_WIN else 0  # CREATE_NO_WINDOW
APP_NAME = "GoyAlma Image"


# ---------------------------------------------------------------- locations
def data_dir() -> Path:
    override = os.environ.get("GOYALMA_IMAGE_HOME")
    if override:
        path = Path(override)
    elif IS_WIN:
        path = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / APP_NAME
    elif IS_MAC:
        path = Path.home() / "Library" / "Application Support" / APP_NAME
    else:
        path = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def documents_dir() -> Path:
    if IS_WIN:
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(260)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:
                return Path(buf.value)
        except Exception:
            pass
    return Path.home() / "Documents"


def output_dir() -> Path:
    override = os.environ.get("GOYALMA_IMAGE_HOME")
    path = Path(override) / "Output" if override else documents_dir() / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def model_dir() -> Path:
    return data_dir() / "model"


def logs_dir() -> Path:
    path = data_dir() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def engine_root() -> Path:
    """Folder with the bundled engine builds: <app>/../engine (macOS: Contents/Resources/engine)."""
    override = os.environ.get("GOYALMA_IMAGE_ENGINE")
    return Path(override) if override else APP_DIR.parent / "engine"


def engine_variants():
    """Engine builds to try, best first: [(name, executable)]."""
    root = engine_root()
    exe = "sd-server.exe" if IS_WIN else "sd-server"
    if IS_WIN:
        out = []
        if vulkan_available() and (root / "vulkan" / exe).exists():
            out.append(("vulkan", root / "vulkan" / exe))
        if (root / "cpu" / exe).exists():
            out.append(("cpu", root / "cpu" / exe))
        return out
    return [("metal", root / exe)] if (root / exe).exists() else []


def vulkan_available() -> bool:
    if not IS_WIN:
        return False
    system32 = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    return (system32 / "vulkan-1.dll").exists()


# ---------------------------------------------------------------- hardware
def _run(cmd, timeout=8, cwd=None):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=cwd,
                              encoding="utf-8", errors="replace", creationflags=NO_WINDOW).stdout.strip()
    except Exception:
        return ""


def total_ram_gb() -> float:
    try:
        if IS_MAC:
            return int(_run(["sysctl", "-n", "hw.memsize"]) or 0) / 2 ** 30
        if IS_WIN:
            import ctypes

            class MEM(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            m = MEM(); m.dwLength = ctypes.sizeof(MEM)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return m.ullTotalPhys / 2 ** 30
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2 ** 30
    except Exception:
        return 0.0


def list_devices(exe: Path):
    """ggml devices the engine build can use: [(name, description)]; CPU entries are left out."""
    out = _run([str(exe), "--list-devices"], timeout=25, cwd=str(exe.parent))
    devices = []
    for line in out.splitlines():
        name, _, desc = line.partition("\t")
        name = name.strip()
        if name and re.match(r"^(MTL|Metal|Vulkan|CUDA)\d*", name, re.I):
            devices.append((name, desc.strip()))
    return devices


_HW = None


def hardware(refresh=False) -> dict:
    global _HW
    if _HW is not None and not refresh:
        return _HW
    machine = platform.machine().lower()
    info = {"os": "macOS" if IS_MAC else "Windows" if IS_WIN else platform.system(),
            "os_version": platform.mac_ver()[0] if IS_MAC else platform.version(),
            "arch": machine, "cpu_count": os.cpu_count() or 1, "ram_gb": round(total_ram_gb(), 1),
            "free_disk_gb": round(shutil.disk_usage(data_dir()).free / 2 ** 30, 1),
            "supported": True, "unsupported_reason": ""}
    if IS_MAC:
        chip = _run(["sysctl", "-n", "machdep.cpu.brand_string"])
        info["chip"] = chip
        if machine != "arm64":
            info["supported"] = False
            info["unsupported_reason"] = ("Bu Mac Intel prosessorludur. GöyAlma Image Apple Silicon "
                                          "(M1 və daha yeni) Mac-lər üçündür.")
        info["accelerator"] = "metal"
        info["accelerator_label"] = f"{chip} · GPU (Metal)"
        info["gpu"] = chip
    else:
        info["chip"] = platform.processor()
        if IS_WIN and machine not in ("amd64", "x86_64"):
            info["supported"] = False
            info["unsupported_reason"] = "64-bit Windows (x64) tələb olunur."
        gpu = None
        for name, exe in engine_variants():
            if name == "vulkan":
                devs = list_devices(exe)
                if devs:
                    gpu = devs[0][1] or devs[0][0]
        if gpu:
            info["accelerator"], info["accelerator_label"], info["gpu"] = "vulkan", f"{gpu} · GPU (Vulkan)", gpu
        else:
            info["accelerator"] = "cpu"
            info["accelerator_label"] = f"Prosessor (CPU) · {info['cpu_count']} nüvə"
            info["gpu"] = ""
    info["package"] = choose_package(info)
    info["low_ram"] = 0 < info["ram_gb"] < 7.5
    _HW = info
    return info


def choose_package(hw) -> str:
    """'full' needs about 16 GB of RAM; smaller computers get the lighter quantisation."""
    return "full" if hw["ram_gb"] >= MANIFEST["packages"]["full"]["min_ram_gb"] else "compact"


def package(name=None) -> dict:
    name = name or installed_package() or hardware()["package"]
    return dict(MANIFEST["packages"][name], name=name)


def installed_package():
    try:
        name = json.loads((model_dir() / "ready.json").read_text())["package"]
        return name if name in MANIFEST["packages"] else None
    except Exception:
        return None


def model_file(f) -> Path:
    return model_dir() / f.get("dest", f["path"].split("/")[-1])


def model_paths(name=None) -> dict:
    return {f["role"]: model_file(f) for f in package(name)["files"]}


def model_ready() -> bool:
    name = installed_package()
    if not name:
        return False
    pkg = MANIFEST["packages"][name]
    try:
        marker = json.loads((model_dir() / "ready.json").read_text())
        return marker["id"] == pkg["id"] and all(model_file(f).stat().st_size == f["size"] for f in pkg["files"])
    except Exception:
        return False


def engine_ready() -> bool:
    return bool(engine_variants())


def is_ready() -> bool:
    return engine_ready() and model_ready()


# ---------------------------------------------------------------- setup job
class Cancelled(Exception):
    pass


class Setup:
    """Thread-safe setup job; the UI polls snapshot()."""

    STEPS = [("check", "Kompüter yoxlanılır"), ("model", "Şəkil modeli yüklənir"),
             ("verify", "Model yoxlanılır"), ("warmup", "İlk şəkil çəkilir")]
    WEIGHTS = {"check": 1, "model": 80, "verify": 4, "warmup": 15}

    def __init__(self, warmup=None):
        self.lock = threading.Lock()
        self.warmup = warmup  # callable(progress_fn) supplied by the server
        self.thread = None
        self.cancel_flag = threading.Event()
        self.reset()

    def reset(self):
        self.state = "idle"  # idle | running | done | failed | cancelled
        self.error = ""
        self.steps = {k: {"id": k, "title": t, "status": "pending", "detail": "", "progress": 0.0}
                      for k, t in self.STEPS}
        pkg = package(hardware()["package"]) if not model_ready() else package()
        self.steps["model"]["title"] = f"Şəkil modeli yüklənir (≈{sum(f['size'] for f in pkg['files']) / 1e9:.1f} GB)"
        self.bytes_total = sum(f["size"] for f in pkg["files"])
        self.bytes_done = 0
        self.speed = 0.0

    def snapshot(self):
        with self.lock:
            order = [k for k, _ in self.STEPS]
            total = sum(self.WEIGHTS.values())
            done = sum(self.WEIGHTS[k] * (1.0 if self.steps[k]["status"] in ("done", "skipped")
                                          else self.steps[k]["progress"]) for k in order)
            remaining = None
            if self.state == "running" and self.speed > 0 and self.steps["model"]["status"] == "running":
                remaining = int((self.bytes_total - self.bytes_done) / self.speed)
            return {"state": self.state, "error": self.error, "overall": round(done / total, 4),
                    "steps": [dict(self.steps[k]) for k in order], "model_bytes": self.bytes_done,
                    "model_total": self.bytes_total, "speed": self.speed, "eta_seconds": remaining}

    def _set(self, key, **kw):
        with self.lock:
            self.steps[key].update(kw)

    def start(self):
        with self.lock:
            if self.state == "running":
                return
        self.reset()
        self.cancel_flag.clear()
        self.state = "running"
        self.thread = threading.Thread(target=self._run, name="setup", daemon=True)
        self.thread.start()

    def cancel(self):
        self.cancel_flag.set()

    def _check_cancel(self):
        if self.cancel_flag.is_set():
            raise Cancelled()

    def _run(self):
        log = logs_dir() / "setup.log"
        try:
            with open(log, "a", encoding="utf-8") as self.log:
                self.log.write(f"\n=== setup {time.strftime('%Y-%m-%d %H:%M:%S')} {json.dumps(hardware(refresh=True))}\n")
                self._step_check()
                if model_ready():
                    for k in ("model", "verify"):
                        self._set(k, status="skipped", detail="Artıq yüklənib", progress=1.0)
                else:
                    self._step_model()
                    self._step_verify()
                self._check_cancel()
                self._step_warmup()
            with self.lock:
                self.state = "done"
        except Cancelled:
            with self.lock:
                self.state = "cancelled"
                self.error = "Quraşdırma dayandırıldı. Yenidən başladanda qaldığı yerdən davam edəcək."
        except Exception as exc:
            with self.lock:
                self.state = "failed"
                self.error = friendly_error(exc)
                for s in self.steps.values():
                    if s["status"] == "running":
                        s["status"] = "failed"
            try:
                with open(log, "a", encoding="utf-8") as f:
                    import traceback
                    traceback.print_exc(file=f)
            except Exception:
                pass

    def _step_check(self):
        self._set("check", status="running")
        hw = hardware()
        if not hw["supported"]:
            raise RuntimeError(hw["unsupported_reason"])
        if not engine_ready():
            raise RuntimeError("Şəkil mühərriki tapılmadı. Proqramı yenidən quraşdırın.")
        if IS_WIN and not vc_runtime_ok():
            self._set("check", detail="Microsoft Visual C++ Runtime quraşdırılır…")
            ensure_vc_runtime(lambda m: (self.log.write(m + "\n"), self.log.flush()))
        free = shutil.disk_usage(data_dir()).free / 2 ** 30
        need = 0.0 if model_ready() else self._missing_bytes() / 2 ** 30
        if free < need + 1.0:
            raise RuntimeError(f"Diskdə kifayət qədər boş yer yoxdur: {need + 1:.1f} GB lazımdır, {free:.1f} GB boşdur.")
        self._set("check", status="done", progress=1.0, detail=hw["accelerator_label"])

    def _missing_bytes(self):
        pkg = package(hardware()["package"])
        missing = 0
        for f in pkg["files"]:
            dest = model_file(f)
            have = dest.stat().st_size if dest.exists() else 0
            part = dest.with_suffix(dest.suffix + ".part")
            if part.exists():
                have = max(have, part.stat().st_size)
            missing += max(0, f["size"] - have) if have != f["size"] else 0
        return missing

    def _seed_candidates(self, f):
        """Copies already on this computer (e.g. the developer's own), reused only after a SHA-256 check."""
        roots = [os.environ.get("GOYALMA_IMAGE_MODEL_SEED", ""), str(Path.home() / "LocalAI" / "Z-Image-Turbo")]
        for r in filter(None, roots):
            p = Path(r) / model_file(f).name
            if p.is_file() and p.stat().st_size == f["size"]:
                yield p

    def _step_model(self):
        self._set("model", status="running", detail="Bağlantı qurulur…")
        mdir = model_dir()
        mdir.mkdir(parents=True, exist_ok=True)
        pkg = package(hardware()["package"])
        (mdir / "ready.json").unlink(missing_ok=True)
        done_bytes = 0
        window = []
        for f in pkg["files"]:
            dest = model_file(f)
            ok = dest.with_suffix(dest.suffix + ".ok")
            if dest.exists() and dest.stat().st_size == f["size"] and ok.exists() and ok.read_text().strip() == f["sha256"]:
                done_bytes += f["size"]
                continue
            seeded = False
            for seed in self._seed_candidates(f):
                self._set("model", detail=f"Kompüterdəki nüsxə yoxlanılır: {dest.name}")
                if sha256_file(seed, self.cancel_flag) == f["sha256"]:
                    tmp = dest.with_suffix(dest.suffix + ".part")
                    tmp.unlink(missing_ok=True)
                    try:
                        os.link(seed, tmp)
                    except OSError:
                        shutil.copyfile(seed, tmp)
                    os.replace(tmp, dest)
                    ok.write_text(f["sha256"])
                    seeded = True
                    break
            if seeded:
                done_bytes += f["size"]
                with self.lock:
                    self.bytes_done = done_bytes
                    self.steps["model"]["progress"] = done_bytes / self.bytes_total
                continue

            def progress(n, base=done_bytes):
                now = time.time()
                window.append((now, base + n))
                while window and now - window[0][0] > 6:
                    window.pop(0)
                speed = (window[-1][1] - window[0][1]) / max(window[-1][0] - window[0][0], 0.5) if len(window) > 1 else 0
                with self.lock:
                    self.bytes_done = base + n
                    self.speed = speed
                    self.steps["model"]["progress"] = (base + n) / self.bytes_total
                    self.steps["model"]["detail"] = (f"{(base + n) / 1e9:.2f} / {self.bytes_total / 1e9:.2f} GB"
                                                     + (f" · {speed / 2**20:.1f} MB/s" if speed else ""))
            url = f"https://huggingface.co/{f['repo']}/resolve/{f['rev']}/{f['path']}"
            download(url, dest, f["size"], f["sha256"], progress, self.cancel_flag, self.log,
                     on_verify=lambda: self._set("model", detail=f"Yoxlanılır: {dest.name}"))
            ok.write_text(f["sha256"])
            done_bytes += f["size"]
        with self.lock:
            self.bytes_done = done_bytes
        self._set("model", status="done", progress=1.0, detail=f"{self.bytes_total / 1e9:.2f} GB")

    def _step_verify(self):
        self._set("verify", status="running", detail="Fayllar yoxlanılır…")
        pkg = package(hardware()["package"])
        for f in pkg["files"]:
            p = model_file(f)
            if not p.exists() or p.stat().st_size != f["size"]:
                raise RuntimeError(f"Model faylı natamamdır: {p.name}")
        (model_dir() / "ready.json").write_text(json.dumps({"id": pkg["id"], "package": pkg["name"],
                                                            "installed": time.strftime("%Y-%m-%d %H:%M:%S")}))
        # files of the other package are no longer needed
        keep = {model_file(f).name for f in pkg["files"]}
        for other in MANIFEST["packages"].values():
            for f in other["files"]:
                p = model_file(f)
                if p.name not in keep:
                    for q in (p, p.with_suffix(p.suffix + ".ok"), p.with_suffix(p.suffix + ".part")):
                        q.unlink(missing_ok=True)
        self._set("verify", status="done", progress=1.0, detail="SHA-256 uyğundur")

    def _step_warmup(self):
        self._set("warmup", status="running", detail="Model yaddaşa yüklənir…")
        if self.warmup:
            self.warmup(lambda detail, p=None: self._set("warmup", detail=detail, **({"progress": p} if p is not None else {})))
        self._set("warmup", status="done", progress=1.0, detail="Hazırdır")


# ---------------------------------------------------------------- Microsoft Visual C++ runtime (Windows)
VC_DLLS = ("msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll")
VC_MISSING_MESSAGE = ("Kompüterdə «Microsoft Visual C++ Runtime» quraşdırılmayıb — şəkil mühərriki onsuz işləmir. "
                      "Açılan Windows pəncərəsində icazə verin və ya GöyAlma Image quraşdırıcısını yenidən işə salın.")


def vc_runtime_ok() -> bool:
    if not IS_WIN:
        return True
    system32 = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    return all((system32 / name).exists() for name in VC_DLLS)


def ensure_vc_runtime(log=None) -> None:
    if vc_runtime_ok():
        return
    exe = APP_DIR.parent / "redist" / "vc_redist.x64.exe"
    if exe.exists():
        try:
            code = subprocess.run([str(exe), "/install", "/passive", "/norestart"], timeout=900).returncode
            if log:
                log(f"vc_redist exit code {code}")
        except Exception as exc:
            if log:
                log(f"vc_redist failed: {exc}")
    if not vc_runtime_ok():
        raise RuntimeError(VC_MISSING_MESSAGE)


# ---------------------------------------------------------------- downloads
def sha256_file(path: Path, cancel=None) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            block = fh.read(8 * 2 ** 20)
            if not block:
                return h.hexdigest()
            h.update(block)


def download(url, dest: Path, size: int, sha: str, progress, cancel, log, attempts=8, on_verify=None):
    """Resumable HTTPS download to dest (via dest.part), verified by size and SHA-256."""
    part = dest.with_suffix(dest.suffix + ".part")
    headers = {"User-Agent": f"GoyAlmaImage/{MANIFEST['version']} ({platform.system()})"}
    for attempt in range(1, attempts + 1):
        if cancel.is_set():
            raise Cancelled()
        have = part.stat().st_size if part.exists() else 0
        if have > size:
            part.unlink(); have = 0
        try:
            if have < size:
                req = urllib.request.Request(url, headers=dict(headers, **({"Range": f"bytes={have}-"} if have else {})))
                with urllib.request.urlopen(req, timeout=60) as resp:
                    if have and resp.status != 206:  # server ignored Range: start over
                        have = 0
                    with open(part, "ab" if have else "wb") as out:
                        while True:
                            if cancel.is_set():
                                raise Cancelled()
                            block = resp.read(2 ** 20)
                            if not block:
                                break
                            out.write(block)
                            have += len(block)
                            progress(have)
            if have != size:
                raise IOError(f"natamam yükləmə ({have} / {size})")
            progress(size)
            if on_verify:
                on_verify()
            if sha256_file(part, cancel) != sha:
                part.unlink(missing_ok=True)
                raise IOError("SHA-256 uyğun gəlmədi, fayl yenidən yüklənəcək")
            os.replace(part, dest)
            return
        except Cancelled:
            raise
        except Exception as exc:
            log.write(f"download {url} attempt {attempt}: {exc}\n"); log.flush()
            if attempt == attempts:
                raise RuntimeError(f"Model yüklənmədi ({dest.name}): {exc}")
            for _ in range(min(30, 2 ** attempt)):
                if cancel.is_set():
                    raise Cancelled()
                time.sleep(1)


def friendly_error(exc) -> str:
    text = str(exc)
    low = text.lower()
    if any(k in low for k in ("urlopen error", "name or service", "getaddrinfo", "timed out", "connection")):
        return ("İnternet bağlantısı alınmadı. Bağlantını yoxlayıb «Yenidən cəhd et» düyməsini sıxın — "
                "yükləmə qaldığı yerdən davam edəcək.\n\n" + text)
    if "msvcp140" in low or "winerror 126" in low:
        return VC_MISSING_MESSAGE + "\n\n" + text
    if "no space" in low or "errno 28" in low:
        return "Diskdə yer qalmadı. Yer boşaldıb yenidən cəhd edin.\n\n" + text
    return text
