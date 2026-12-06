import asyncio
import base64
import logging
import os
import tempfile
import wave
from contextlib import asynccontextmanager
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
MODEL_PATH = MODEL_DIR / "kieron.onnx"
MODEL_CONFIG_PATH = MODEL_DIR / "kieron.onnx.json"
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
if GEMINI_API_KEY.lower() in {"your_key_here", "your-gemini-api-key"}:
    GEMINI_API_KEY = ""
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
VOICE_ENABLED = os.getenv("VOICE_ENABLED", "true").lower() in {"1", "true", "yes", "on"}
MAX_HISTORY_MESSAGES = 40
MAX_MESSAGE_LENGTH = 2000
MAX_AUDIO_BYTES = 10 * 1024 * 1024

voice = None
voice_status = "Text-Only Fallback"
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


def _load_voice():
    global voice, voice_status

    if not VOICE_ENABLED:
        voice_status = "Text-Only Fallback"
        logger.info("Voice synthesis is disabled by configuration.")
        return
    if not MODEL_PATH.is_file() or not MODEL_CONFIG_PATH.is_file():
        voice_status = "Text-Only Fallback"
        logger.info("Piper voice model files are not present; using text-only responses.")
        return

    try:
        from piper import PiperVoice

        voice = PiperVoice.load(str(MODEL_PATH), config_path=str(MODEL_CONFIG_PATH))
        voice_status = "Loaded"
        logger.info("Piper voice model loaded.")
    except Exception:
        voice = None
        voice_status = "Text-Only Fallback"
        logger.exception("Could not load the Piper voice model; using text-only responses.")


def _synthesize_audio(text: str) -> str | None:
    if voice is None:
        return None

    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as audio_file:
            temp_path = Path(audio_file.name)
        with wave.open(str(temp_path), "wb") as wav_file:
            voice.synthesize_wav(text, wav_file)
        if temp_path.stat().st_size > MAX_AUDIO_BYTES:
            logger.warning("Generated Piper audio exceeded the response size limit.")
            return None
        return base64.b64encode(temp_path.read_bytes()).decode("ascii")
    except Exception:
        logger.exception("Piper audio synthesis failed; returning the text response only.")
        return None
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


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


@asynccontextmanager
async def lifespan(_: FastAPI):
    await asyncio.to_thread(_load_voice)
    yield


app = FastAPI(title="Keerun.ai", version="1.0.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
async def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "gemini_configured": gemini_client is not None,
        "gemini_model": GEMINI_MODEL,
        "voice_status": voice_status,
        "voice_available": voice is not None,
    }


@app.post("/api/chat", response_model=ChatResponse)
async def chat(request: ChatRequest):
    answer = await asyncio.to_thread(_generate_reply, request.messages)
    audio = (
        await asyncio.to_thread(_synthesize_audio, answer)
        if request.generate_audio and voice is not None
        else None
    )
    return ChatResponse(
        text=answer,
        audio_base64=audio,
        voice_available=voice is not None,
    )
