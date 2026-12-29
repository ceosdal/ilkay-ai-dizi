# AI Series Factory — Kurulum

## 1) Gerekli Kurulum
- Python paketleri: `pip install -r requirements.txt`
- FFmpeg: Video birleştirme, altyazı ve ses miksajı için gereklidir (`sudo apt-get install ffmpeg` / `brew install ffmpeg`).

## 2) İlk Çalıştırma (Dry-Run)
```bash
cp .env.example .env
python autopilot.py --series THE_LOOP_ROOM --dry-run --output-json
