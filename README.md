# Keerun.ai

A small, self-hosted chat app featuring a playful AI persona inspired by Kieron. FastAPI serves the single-page interface and calls Gemini on the server; optional Piper TTS runs locally in the container.

## Requirements

- Docker Engine with the Docker Compose plugin
- A Gemini API key from Google AI Studio
- Optional: a Piper voice model pair for Kieron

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

If `GEMINI_API_KEY` is unset or still has the example value, the site loads but chat requests return a configuration error. Voice synthesis is optional; the app starts in text-only mode until the voice files are installed.

Use the **Voice chat** and **Text-only** controls above the message box to pick a reply mode. Text-only mode skips voice synthesis and hides replay controls; it does not play audio.

## Add the Kieron voice

Put both Piper voice files directly in the repository's top-level `models/` folder (the same level as `app/` and `docker-compose.yml`). Name the files exactly:

```text
keerun.ai/
└── models/
    ├── kieron.onnx
    └── kieron.onnx.json
```

The `.onnx` file is the voice model; the matching `.onnx.json` file is its Piper configuration. These two files are allowed in Git so they can be deployed with the project; other ONNX files remain ignored. Set `VOICE_ENABLED=true` in `.env`, then restart the app. If either file is missing or the model cannot load, chat remains available with text-only replies. Use the **Text-only** mode in the app whenever you don't want replies spoken.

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
| `VOICE_ENABLED` | `true` | Try Piper synthesis when the Kieron model pair is present |
| `MODEL_DIR` | `/app/models` | Directory containing the Piper model and JSON config |
| `LOG_LEVEL` | `INFO` | Application log level |

Edit `app/persona.py` to customize Keerun’s voice, catchphrases, and family inside jokes. Conversation history stays in the browser tab and is sent to the backend for each turn.
