"""Runs the bundled stable-diffusion.cpp server (sd-server) as a private child process.

The engine listens on a random loopback port and requires a per-launch API key (given in a file, so it
never appears in the process list). The model stays loaded between images; it is released after a
long idle time so the computer gets its memory back.
"""
import base64
import json
import os
import secrets
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime

import setup_runtime as rt

IDLE_RELEASE_SECONDS = 900


class EngineError(RuntimeError):
    pass


class Cancelled(Exception):
    pass


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Engine:
    def __init__(self, log, settings):
        self.log = log
        self.settings = settings        # dict shared with the app (engine_variant is remembered there)
        self.proc = None
        self.port = 0
        self.key = ""
        self.variant = ""
        self.lock = threading.Lock()    # one generation at a time
        self.start_lock = threading.Lock()
        self.stderr = None
        self.job_id = None
        self.cancel_flag = threading.Event()

    # ------------------------------------------------------------ process
    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def _args(self, exe):
        paths = rt.model_paths()
        args = [str(exe), "--listen-ip", "127.0.0.1", "--listen-port", str(self.port),
                "--api-key-file", str(rt.data_dir() / "engine.key"),
                "--diffusion-model", str(paths["diffusion"]), "--llm", str(paths["llm"]), "--vae", str(paths["vae"]),
                "--cfg-scale", str(rt.MANIFEST["generation"]["cfg_scale"]),
                "--steps", str(rt.MANIFEST["generation"]["steps"]),
                "--weight-residency-ttl", str(IDLE_RELEASE_SECONDS),
                "--max-pending-jobs", "4", "--completed-ttl-seconds", "120", "--no-media-view",
                "--output-dir", str(rt.data_dir() / "engine-output"), "--dgl-dir", str(rt.data_dir() / "engine-dgl"),
                "--model-dir", str(rt.model_dir())]
        hw = rt.hardware()
        if rt.IS_WIN:
            args += ["--offload-to-cpu"]
            if self.variant == "cpu":
                args += ["-t", str(max(1, (hw["cpu_count"] or 2) - 1))]
        if hw.get("low_ram"):
            args += ["--vae-tiling"]
        return args

    def start(self):
        with self.start_lock:
            if self.running():
                return
            variants = rt.engine_variants()
            if not variants:
                raise EngineError("Şəkil mühərriki tapılmadı. Proqramı yenidən quraşdırın.")
            preferred = self.settings.get("engine_variant")
            names = [n for n, _ in variants]
            if preferred in names:
                variants.sort(key=lambda v: v[0] != preferred)
            last = None
            for name, exe in variants:
                try:
                    self._launch(name, exe)
                    return
                except EngineError as exc:
                    last = exc
                    self.log(f"engine {name} failed to start: {exc}")
                    self.stop()
            raise last or EngineError("Şəkil mühərriki başlamadı.")

    def _launch(self, name, exe):
        self.variant = name
        self.port = free_port()
        self.key = secrets.token_urlsafe(24)
        keyfile = rt.data_dir() / "engine.key"
        keyfile.write_text(self.key + "\n", encoding="utf-8")
        try:
            os.chmod(keyfile, 0o600)
        except OSError:
            pass
        for d in ("engine-output", "engine-dgl"):
            (rt.data_dir() / d).mkdir(exist_ok=True)
        self.stderr = open(rt.logs_dir() / "engine.log", "a", encoding="utf-8", errors="replace")
        self.stderr.write(f"\n=== engine {name} start {datetime.now():%Y-%m-%d %H:%M:%S}\n"); self.stderr.flush()
        flags = rt.NO_WINDOW | (0x00004000 if rt.IS_WIN else 0)  # BELOW_NORMAL_PRIORITY_CLASS keeps the desktop smooth
        self.proc = subprocess.Popen(self._args(exe), stdin=subprocess.DEVNULL, stdout=self.stderr, stderr=subprocess.STDOUT,
                                     cwd=str(exe.parent), creationflags=flags)
        deadline = time.time() + 60
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise EngineError(f"mühərrik dayandı (kod {self.proc.returncode})")
            try:
                self._get("/sdcpp/v1/capabilities", timeout=2)
                self.log(f"engine {name} ready on {self.port}")
                return
            except (OSError, EngineError):
                time.sleep(0.25)
        raise EngineError("mühərrik vaxtında cavab vermədi")

    def stop(self):
        proc = self.proc
        self.proc = None
        if proc and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(3)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        if self.stderr:
            try:
                self.stderr.close()
            except Exception:
                pass
            self.stderr = None

    # ------------------------------------------------------------ HTTP
    def _request(self, method, path, body=None, timeout=30):
        data = json.dumps(body).encode("utf-8") if body is not None else (b"" if method == "POST" else None)
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, method=method,
                                     headers={"X-Api-Key": self.key, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as exc:
            try:
                detail = json.loads(exc.read() or b"{}")
            except ValueError:
                detail = {}
            msg = (detail.get("error") or {}).get("message") if isinstance(detail.get("error"), dict) else detail.get("error")
            raise EngineError(msg or f"HTTP {exc.code}")

    def _get(self, path, timeout=30):
        return self._request("GET", path, timeout=timeout)

    # ------------------------------------------------------------ generation
    def generate(self, params, on_progress):
        """Make images. params: prompt, width, height, seed, steps, count. Returns [(png bytes, seed)]."""
        with self.lock:
            for attempt in (1, 2):
                self.start()
                try:
                    return self._generate(params, on_progress)
                except Cancelled:
                    raise
                except EngineError as exc:
                    crashed = not self.running()
                    self.log(f"generate failed ({self.variant}, crashed={crashed}): {exc}")
                    if self.cancel_flag.is_set():
                        raise Cancelled()
                    if not crashed or attempt == 2:
                        raise
                    # the GPU build fell over: use the next build (Windows: CPU) from now on
                    variants = [n for n, _ in rt.engine_variants()]
                    if self.variant in variants and variants.index(self.variant) + 1 < len(variants):
                        self.settings["engine_variant"] = variants[variants.index(self.variant) + 1]
                    self.stop()

    def _generate(self, params, on_progress):
        g = rt.MANIFEST["generation"]
        results = []
        count = max(1, min(4, int(params.get("count", 1))))
        base_seed = int(params.get("seed", -1))
        if base_seed < 0:
            base_seed = secrets.randbelow(2 ** 31 - 1)
        for index in range(count):
            seed = (base_seed + index) % (2 ** 31 - 1)
            body = {"prompt": params["prompt"], "negative_prompt": "", "width": int(params["width"]),
                    "height": int(params["height"]), "seed": seed, "batch_count": 1, "embed_image_metadata": True,
                    "sample_params": {"sample_method": g["sample_method"], "sample_steps": int(params.get("steps", g["steps"])),
                                      "guidance": {"txt_cfg": g["cfg_scale"]}},
                    "preview": "proj", "preview_interval": 1, "output_format": "png"}
            job = self._request("POST", "/sdcpp/v1/img_gen", body)
            self.job_id = job["id"]
            try:
                results.append((self._wait(job["id"], index, count, on_progress), seed))
            finally:
                self.job_id = None
        return results

    def _wait(self, job_id, index, count, on_progress):
        last_preview = None
        while True:
            if self.cancel_flag.is_set():
                try:
                    self._request("POST", f"/sdcpp/v1/jobs/{job_id}/cancel", timeout=5)
                except Exception:
                    pass
            if not self.running():
                raise EngineError("Şəkil mühərriki gözlənilmədən dayandı. Ətraflı: loglar/engine.log")
            try:
                job = self._get(f"/sdcpp/v1/jobs/{job_id}", timeout=30)
            except EngineError:
                raise
            except OSError as exc:
                raise EngineError(f"Mühərriklə əlaqə kəsildi: {exc}")
            status = job.get("status")
            if status == "completed":
                images = (job.get("result") or {}).get("images") or []
                if not images:
                    raise EngineError("Mühərrik boş nəticə qaytardı.")
                return base64.b64decode(images[0]["b64_json"])
            if status == "failed":
                raise EngineError((job.get("error") or {}).get("message") or "Şəkil çəkilmədi.")
            if status == "cancelled":
                raise Cancelled()
            preview = job.get("preview") or None
            png = None
            if preview and preview.get("b64_json") and preview.get("step") != last_preview:
                last_preview = preview.get("step")
                png = preview["b64_json"]
            on_progress(index, count, job.get("progress") or {}, png)
            time.sleep(0.4)

    def cancel(self):
        self.cancel_flag.set()
