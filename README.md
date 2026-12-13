# GöyAlma Image

İstədiyiniz şəkli sözlə təsvir edin, **öz kompüterinizdə, internetsiz** çəkilsin. Pulsuz proqram, macOS (Apple Silicon)
və Windows 10/11 (64-bit) üçün. Hazırlayan: [GöyAlma](https://itsgoyalma.com).

**Yükləmə:** [itsgoyalma.com](https://itsgoyalma.com) və ya bu repozitoriyanın [Releases](../../releases) bölməsi.

## Nə edir

- Şəkli ingilis dilində təsvir edirsiniz (model ingiliscəni başa düşür), proqram onu kompüterin özündə çəkir.
  İnterfeys Azərbaycan dilindədir.
- 7 ölçü (1:1, 4:3, 3:4, 3:2, 2:3, 16:9, 9:16), 3 rejim (Yüksək keyfiyyət ≈1 MP, Normal ≈0,6 MP, Sürətli ≈0,26 MP),
  bir dəfəyə 1–4 şəkil, təkrarlana bilən toxum (seed), canlı önizləmə, qalereya.
- İlk açılışda proqram modeli özü yükləyir, ilk şəkli çəkir, kompüterin sürətini ölçür və ən uyğun rejimi seçir.
  Hər rejimin yanında bu kompüterdə bir şəklin nə qədər çəkəcəyi yazılır.
- Şəkillər `Sənədlər/GoyAlma Image` qovluğunda PNG kimi saxlanılır.

## Model

| Hissə | Model | Lisenziya |
| --- | --- | --- |
| Şəkil modeli | [Z-Image-Turbo](https://huggingface.co/Tongyi-MAI/Z-Image-Turbo) (6B, 8 addım), GGUF: [leejet/Z-Image-Turbo-GGUF](https://huggingface.co/leejet/Z-Image-Turbo-GGUF) | Apache 2.0 |
| Mətn kodlayıcısı | [Qwen3-4B-Instruct-2507](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507), GGUF: [unsloth](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF) | Apache 2.0 |
| Avtokodlayıcı (VAE) | FLUX.1 VAE ([Comfy-Org/z_image_turbo](https://huggingface.co/Comfy-Org/z_image_turbo)) | Apache 2.0 |

Kompüterin yaddaşına görə iki paketdən biri yüklənir: **Tam keyfiyyət** (16 GB RAM və çox; Q6_K, ≈8,9 GB) və ya
**Yüngül** (Q4_K, ≈6,7 GB). Bütün fayllar sabit reviziyadan yüklənir və SHA-256 ilə yoxlanılır.

## Mühərrik

- [stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp) (`sd-server`, MIT) şəkli çəkir.
- **macOS:** Metal (Apple GPU). Mühərrik `build/build_engine_mac.sh` ilə sabit versiyadan qurulur (macOS 13.3+).
- **Windows:** Vulkan, yəni NVIDIA, AMD və Intel ekran kartlarının hamısı. Ekran kartı yoxdursa və ya Vulkan işləmirsə,
  proqram özü CPU versiyasına keçir. Rəsmi buraxılışların SHA-256 cəmləri `vendor/SHA256SUMS-engines` faylındadır.
- Mühərrik yalnız `127.0.0.1` ünvanında, hər açılışda yeni təsadüfi açarla işləyir.

## Məxfilik

Təsvirləriniz və şəkilləriniz heç yerə göndərilmir. Proqram internetə yalnız üç halda çıxır: ilk açılışda modeli
Hugging Face-dən yükləyəndə, `itsgoyalma.com/downloads/goyalma-image/latest.json` ilə yeni versiyanı yoxlayanda və siz
«itsgoyalma.com» düyməsini basanda.

### Quraşdırma zamanı təhlükəsizlik xəbərdarlığı

Proqram Apple və Microsoft-un pullu rəsmi tərtibatçı sertifikatı ilə imzalanmayıb, ona görə sistem ilk dəfə xəbərdarlıq
göstərir. Antivirusu söndürməyə ehtiyac yoxdur:

- **Windows:** «Windows protected your PC» pəncərəsində **More info → Run anyway**.
- **macOS:** proqramı Applications-a köçürün, bir dəfə açmağa çalışın, sonra
  **System Settings → Privacy & Security → Open Anyway**.

## Quruluş

| Qovluq | Nədir |
| --- | --- |
| `app/` | Ortaq nüvə: yerli server (`server.py`), quraşdırma və model yükləmə (`setup_runtime.py`), şəkil mühərriki (`engine.py`), interfeys (`ui/`) |
| `mac/` | macOS pəncərəsi (Swift + WKWebView) |
| `windows/` | Windows quraşdırıcısı (NSIS); interfeys Microsoft Edge-in tətbiq pəncərəsində açılır |
| `build/` | `build_engine_mac.sh`, `build_mac.sh` (DMG), `build_windows.sh` (Setup.exe), loqo və şəkillər (`make_art.swift`) |

## Qurmaq

macOS-da (Apple Silicon), Xcode Command Line Tools, Homebrew `cmake`, `makensis` və `librsvg` (loqo `app/ui/logo.svg`-dən çəkilir), `vendor/README.md`-dəki fayllarla:

```bash
python3 -m venv .build-venv && .build-venv/bin/pip install dmgbuild pillow
zsh build/build_engine_mac.sh
zsh build/build_mac.sh
zsh build/build_windows.sh
```

Nəticə `dist/` qovluğuna yazılır.

## Lisenziyalar

- Bu repozitoriyadakı kod: [MIT](LICENSE).
- Modellər: Apache 2.0 (yuxarıdakı cədvəl). Yaradılan şəkillərdən şəxsi və kommersiya məqsədilə istifadə etmək olar.
- Real insanların razılığı olmadan onların təsvirini yaratmayın; aldatma və saxtakarlıq üçün istifadə etməyin.
