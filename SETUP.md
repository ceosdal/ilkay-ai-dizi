# Kurulum

## 1) Kurulum
```bash
pip install -r requirements.txt
```

FFmpeg gerekir:
- Ubuntu / Debian: `sudo apt-get install ffmpeg`
- macOS: `brew install ffmpeg`
- Windows: FFmpeg zip indirip `bin` klasörünü PATH’e ekle

## 2) `.env`
`.env.example` dosyasını kopyala ve doldur.

### Minimum başlangıç
```env
PUBLISH_MODE=dry_run
OPENAI_API_KEY=
UNIFIED_SOCIAL_API_URL=
UNIFIED_SOCIAL_API_KEY=
```

### Live yayın için
```env
PUBLISH_MODE=live
UNIFIED_SOCIAL_API_URL=https://...
UNIFIED_SOCIAL_API_KEY=...
```

İstersen ayrıca:
```env
ELEVENLABS_API_KEY=...
ELEVENLABS_VOICE_ID=...
```

## 3) Yerel çalıştırma
Günlük brief + kuyruk + dry-run paket üretimi:
```bash
python autopilot.py --output-json
```

Sadece günlük brief üretmek için:
```bash
python autopilot.py --generate-brief --output-json
```

## 4) GitHub Secrets
Aynı değerleri GitHub Secrets’a ekle:
- `OPENAI_API_KEY`
- `UNIFIED_SOCIAL_API_URL`
- `UNIFIED_SOCIAL_API_KEY`
- `ELEVENLABS_API_KEY`
- `ELEVENLABS_VOICE_ID`

## 5) Otomatik çalışma
Workflow dosyası:
`.github/workflows/autopilot.yml`

Bu workflow:
- her 15 dakikada bir çalışır,
- gece 00:00’da günlük brief üretir,
- çıktıları `outputs/` altında saklar,
- artifact olarak yükler.

## 6) Beklenen akış
Repo artık video üretmez; şunları yapar:
- trend ve performans verisinden günlük brief üretir,
- 3–4 video, 2 carousel, 10 story için üretim listesi çıkarır,
- tekrar eden içerikleri kuyruğa almaz,
- zamanı gelenleri yayın kuyruğundan işler.
