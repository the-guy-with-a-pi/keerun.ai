# Keerun.ai

A small, self-hosted chat app featuring a playful AI persona inspired by Kieron. FastAPI serves the single-page interface and calls Gemini on the server; optional F5-TTS voice cloning runs remotely through the public Hugging Face Space.

## Requirements

- Docker Engine with the Docker Compose plugin
- A Gemini API key from Google AI Studio
- Optional: `models/dad_ref.wav`, a voice reference clip for F5-TTS

## Run locally

1. Copy `.env.example` to `.env` and set `GEMINI_API_KEY`.
2. Start the server:

   ```powershell
   py -3.11 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   uvicorn app.main:app --reload
   ```

3. Open <http://localhost:8000>. Check <http://localhost:8000/api/health> for configuration and voice status.

If `GEMINI_API_KEY` is unset or still has the example value, the site loads but chat requests return a configuration error. Voice synthesis is optional; the app starts in text-only mode until the reference audio is installed.

Use the **Voice chat** and **Text-only** controls above the message box to pick a reply mode. Text-only mode skips voice synthesis and hides replay controls; it does not play audio.

## Add the Kieron voice reference

Put the reference recording at the repository's top-level `models/dad_ref.wav` path:

```text
keerun.ai/
└── models/
    └── dad_ref.wav
```

When the file is present and `VOICE_ENABLED=true`, the app sends it and the configured reference transcript to the `SWivid/F5-TTS` Hugging Face Space for zero-shot voice cloning, using 32 inference steps. The app does not run PyTorch or a speech model locally; generated audio returns as a WAV reply. Remote synthesis is limited to 25 seconds. If the file is missing or the Space is unavailable or slow, text replies still work without audio. If the Space requires authentication, set an optional Hugging Face read token as `HF_TOKEN` in `.env`. Reference audio is sent to Hugging Face when voice mode is used, so only use a recording you have permission to share with that service. `models/dad_ref.wav` is explicitly allowed in Git so it can be deployed with the project; other WAV/ONNX files remain ignored.

## Customize the dad persona

Edit [`app/persona.py`](app/persona.py). Change `SYSTEM_PROMPT` to describe your dad's real personality, usual phrases, humor, interests, and family in-jokes. Adding a few specific examples of how he might answer is more useful than just listing traits. Avoid putting private details in the prompt unless you are comfortable including them in this self-hosted app's configuration.

## Deploy on a Proxmox host

Create a Debian/Ubuntu LXC container or VM with Docker Engine and the Compose plugin installed. Then run:

```sh
git clone <your-github-repository-url> keerun.ai
cd keerun.ai
cp .env.example .env
nano .env
docker compose up -d --build
```

Set `GEMINI_API_KEY` in `.env` before starting. The app is available on port `8080`; allow that port in the host/container firewall as needed. The voice model files in `models/` are included when pulled from Git. To update after pushing changes, run `git pull` followed by `docker compose up -d --build`.

Useful commands:

```sh
docker compose logs -f
docker compose ps
docker compose down
```

## Configuration

| Variable | Default | Description |
| --- | --- | --- |
| `GEMINI_API_KEY` | unset | Server-side Gemini API key; required for chat |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Gemini model name |
| `HF_TOKEN` | unset | Optional Hugging Face read token if the F5-TTS Space requires authentication |
| `VOICE_ENABLED` | `true` | Use remote F5-TTS when `dad_ref.wav` is present |
| `MODEL_DIR` | `/app/models` | Directory containing `dad_ref.wav` |
| `LOG_LEVEL` | `INFO` | Application log level |

Edit `app/persona.py` to customize Keerun’s voice, catchphrases, and family inside jokes. Conversation history stays in the browser tab and is sent to the backend for each turn.
