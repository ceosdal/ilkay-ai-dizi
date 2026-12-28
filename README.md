# Ilkay AI Dizi

A bootstrap for a cartoon-style, faceless AI video factory.

## What it does

- Collects seed trend signals
- Builds a short 15–22 second script
- Plans scenes with consistent brand style
- Renders a vertical MP4 with Pillow + FFmpeg
- Saves the latest run summary to `outputs/last_run.json`

## Current state

This first version is intentionally offline-safe.
Secret keys can be connected later for:

- LLM script generation
- Voice generation
- Social posting / upload APIs

## Run locally

```bash
pip install -r requirements.txt
cp .env.example .env
python autopilot.py --output-json
```

If you want a custom topic:

```bash
python autopilot.py --topic "Müşteri WhatsApp'tan kaybolunca ne olur?"
```

## Files to connect later

- `core/voice.py` for ElevenLabs / OpenAI TTS
- `core/trend_collector.py` for real trend sources
- `core/uploader.py` for YouTube / Instagram / TikTok / LinkedIn APIs

## Notes

- The renderer needs `ffmpeg` on PATH.
- Brand colors live in `.env.example` and `config.example.yaml`.
- Outputs are written to `exports/`.
