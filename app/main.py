import asyncio
import base64
import logging
import os
import threading
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from google import genai
from google.genai import types
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.persona import SYSTEM_PROMPT

load_dotenv()

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("keerun")

APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"
MODEL_DIR = Path(os.getenv("MODEL_DIR", "/app/models"))
REFERENCE_AUDIO_PATH = MODEL_DIR / "dad_ref.wav"
REFERENCE_TEXT = (
    "Hey, can you check the probably garage fridge, um probably bottom left drawer, "
    "just to see if there's any red potatoes in there."
)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
if GEMINI_API_KEY.lower() in {"your_key_here", "your-gemini-api-key"}:
    GEMINI_API_KEY = ""
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
HF_TOKEN = os.getenv("HF_TOKEN", "").strip() or None
VOICE_ENABLED = os.getenv("VOICE_ENABLED", "true").lower() in {"1", "true", "yes", "on"}
TTS_TIMEOUT_SECONDS = 25
MAX_HISTORY_MESSAGES = 40
MAX_MESSAGE_LENGTH = 2000
MAX_AUDIO_BYTES = 10 * 1024 * 1024

_tts_client = None
_tts_client_lock = threading.Lock()
gemini_client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=MAX_MESSAGE_LENGTH)


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    messages: list[ChatMessage] = Field(min_length=1, max_length=MAX_HISTORY_MESSAGES)
    generate_audio: bool = True

    @model_validator(mode="after")
    def validate_turn_order(self):
        if self.messages[-1].role != "user":
            raise ValueError("The conversation must end with a user message.")
        if any(
            previous.role == current.role
            for previous, current in zip(self.messages, self.messages[1:])
        ):
            raise ValueError("Conversation roles must alternate.")
        return self


class ChatResponse(BaseModel):
    text: str
    audio_base64: str | None
    voice_available: bool


def _get_tts_client():
    global _tts_client

    if _tts_client is None:
        with _tts_client_lock:
            if _tts_client is None:
                from gradio_client import Client

                _tts_client = Client(
                    "SWivid/F5-TTS",
                    token=HF_TOKEN,
                    max_workers=1,
                    verbose=False,
                    analytics_enabled=False,
                    httpx_kwargs={"timeout": TTS_TIMEOUT_SECONDS},
                )
    return _tts_client


def _audio_path_from_result(result) -> Path:
    audio_result = result[0] if isinstance(result, (list, tuple)) else result
    if isinstance(audio_result, dict):
        audio_result = audio_result.get("path") or audio_result.get("name")
    elif not isinstance(audio_result, (str, os.PathLike)):
        audio_result = getattr(audio_result, "path", None)
    if not isinstance(audio_result, (str, os.PathLike)):
        raise ValueError("F5-TTS did not return a local audio file.")

    audio_path = Path(audio_result)
    if not audio_path.is_file():
        raise ValueError("F5-TTS returned an audio file that is not available locally.")
    return audio_path


def _synthesize_audio(text: str) -> str | None:
    if not VOICE_ENABLED or not REFERENCE_AUDIO_PATH.is_file():
        return None

    job = None
    try:
        from gradio_client import handle_file

        client = _get_tts_client()
        job = client.submit(
            ref_audio_input=handle_file(str(REFERENCE_AUDIO_PATH)),
            ref_text_input=REFERENCE_TEXT,
            gen_text_input=text,
            remove_silence=False,
            randomize_seed=True,
            seed_input=0,
            cross_fade_duration_slider=0.15,
            nfe_slider=32,
            speed_slider=1.0,
            api_name="/basic_tts",
        )
        result = job.result(timeout=TTS_TIMEOUT_SECONDS)
        audio_path = _audio_path_from_result(result)
        audio_bytes = audio_path.read_bytes()
        if len(audio_bytes) > MAX_AUDIO_BYTES:
            logger.warning("Generated F5-TTS audio exceeded the response size limit.")
            return None
        if not audio_bytes.startswith(b"RIFF"):
            raise ValueError("F5-TTS returned a file that is not a WAV audio stream.")
        return base64.b64encode(audio_bytes).decode("ascii")
    except TimeoutError:
        if job is not None:
            job.cancel()
        logger.warning("F5-TTS exceeded the %s-second timeout.", TTS_TIMEOUT_SECONDS)
        return None
    except Exception:
        logger.exception("F5-TTS synthesis failed; returning the text response only.")
        return None


def _generate_reply(messages: list[ChatMessage]) -> str:
    if gemini_client is None:
        raise HTTPException(
            status_code=503,
            detail="Gemini is not configured. Set GEMINI_API_KEY in your .env file.",
        )

    contents = [
        types.Content(
            role="model" if message.role == "assistant" else "user",
            parts=[types.Part.from_text(text=message.content)],
        )
        for message in messages
    ]
    try:
        response = gemini_client.models.generate_content(
            model=GEMINI_MODEL,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                temperature=0.8,
                max_output_tokens=220,
            ),
        )
    except Exception as exc:
        logger.exception("Gemini request failed.")
        raise HTTPException(
            status_code=502,
            detail="Keerun couldn't reach Gemini just now. Please try again.",
        ) from exc

    answer = (response.text or "").strip()
    if not answer:
        logger.error("Gemini returned an empty response.")
        raise HTTPException(
            status_code=502,
            detail="Gemini returned an empty response. Please try again.",
        )
    return answer


app = FastAPI(title="Keerun.ai", version="1.0.0")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
async def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
async def health():
    voice_available = REFERENCE_AUDIO_PATH.is_file()
    return {
        "status": "ok",
        "gemini_configured": gemini_client is not None,
        "gemini_model": GEMINI_MODEL,
        "voice_status": "Loaded" if voice_available else "Text-Only Fallback",
        "voice_available": voice_available,
    }


@app.post("/api/chat", response_model=ChatResponse)
async def chat(request: ChatRequest):
    answer = await asyncio.to_thread(_generate_reply, request.messages)
    audio = None
    if request.generate_audio and VOICE_ENABLED and REFERENCE_AUDIO_PATH.is_file():
        try:
            audio = await asyncio.wait_for(
                asyncio.to_thread(_synthesize_audio, answer),
                timeout=TTS_TIMEOUT_SECONDS,
            )
        except asyncio.TimeoutError:
            logger.warning("F5-TTS exceeded the %s-second request timeout.", TTS_TIMEOUT_SECONDS)
    return ChatResponse(
        text=answer,
        audio_base64=audio,
        voice_available=REFERENCE_AUDIO_PATH.is_file(),
    )
