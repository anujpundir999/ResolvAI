import asyncio
import os
import re
import textwrap
from dataclasses import dataclass

import edge_tts
from dotenv import load_dotenv
from groq import AsyncGroq, GroqError

from app.agent import AgentAnswer, run_agent
from app.conversation import ConversationMemory
from app.ingest_policies import PROJECT_ROOT
from app.pii import redact_pii

MAX_AUDIO_BYTES = 25_000_000
MAX_SPEECH_CHARACTERS = 200
AUDIO_EXTENSIONS = {
    "audio/wav": "wav",
    "audio/webm": "webm",
    "audio/ogg": "ogg",
    "audio/mp4": "mp4",
}
DIGIT_WORDS = {
    "zero": "0", "oh": "0", "one": "1", "two": "2", "three": "3",
    "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
    "o": "0",
}
DIGIT_TOKEN = rf"(?:{'|'.join(DIGIT_WORDS)}|[0-9])"
SPOKEN_ID = re.compile(
    rf"\bE[ \t.-]*(?P<digits>[0-9]{{3}}|"
    rf"{DIGIT_TOKEN}(?:[ \t-]*{DIGIT_TOKEN}){{2}}(?![ \t-]+{DIGIT_TOKEN}\b))\b",
    re.IGNORECASE,
)
REDACTION_MARKER = re.compile(r"\[REDACTED_(EMAIL|PHONE|AADHAAR|PAN)\]")


class VoiceError(Exception):
    pass


@dataclass(frozen=True)
class SpeechAudio:
    data: bytes
    mime_type: str
    provider: str


@dataclass(frozen=True)
class VoiceTurn:
    transcript: str
    answer: AgentAnswer
    speech: SpeechAudio | None


def normalize_employee_ids(transcript: str) -> str:
    def replace(match: re.Match[str]) -> str:
        tokens = re.findall(DIGIT_TOKEN, match.group("digits").lower())
        return "E" + "".join(DIGIT_WORDS.get(token, token) for token in tokens)

    return SPOKEN_ID.sub(replace, transcript)


def short_spoken_answer(text: str) -> str:
    lines = [line.strip() for line in redact_pii(text).splitlines() if line.strip()]
    if len(lines) > 1 and all(line.startswith("- ") for line in lines[1:]):
        # Keep all leave-balance or profile fields in a second spoken sentence.
        text = f"{lines[0].rstrip('.')}. " + ", ".join(line[2:] for line in lines[1:]) + "."
    else:
        text = " ".join(lines)

    # Orpheus interprets square brackets as directions, so speak the redaction labels as words.
    text = REDACTION_MARKER.sub(lambda match: f"redacted {match.group(1).lower()}", redact_pii(text))
    sentences = re.split(r"(?<=[.!?])\s+", text)
    short = " ".join(sentences[:2])
    if len(short) > MAX_SPEECH_CHARACTERS:
        short = textwrap.shorten(
            sentences[0], width=MAX_SPEECH_CHARACTERS, placeholder="..."
        )
    return short.strip()


async def transcribe(audio: bytes, *, mime_type: str = "audio/wav") -> str:
    if not audio or len(audio) > MAX_AUDIO_BYTES:
        raise VoiceError("Record a question shorter than 25 MB and try again.")
    mime_type = mime_type.split(";", 1)[0].strip().lower()
    if mime_type not in AUDIO_EXTENSIONS:
        raise VoiceError("This recording format is unsupported. Try recording again.")
    model = os.environ.get("STT_MODEL")
    if not model or not os.environ.get("GROQ_API_KEY"):
        raise VoiceError("Configure STT_MODEL and GROQ_API_KEY to record questions.")

    try:
        async with AsyncGroq(timeout=30.0, max_retries=0) as client:
            response = await client.audio.transcriptions.create(
                model=model,
                file=(f"recording.{AUDIO_EXTENSIONS[mime_type]}", audio, mime_type),
                language="en",
                prompt="HR and IT helpdesk questions. Employee IDs are the letter E followed by three digits.",
                response_format="json",
                temperature=0.0,
            )
    except GroqError as error:
        raise VoiceError("Speech transcription is unavailable. Please try again.") from error

    transcript = response.text.strip()
    if not transcript:
        raise VoiceError("No speech was detected. Please record your question again.")
    return normalize_employee_ids(transcript)


async def _groq_speech(text: str) -> SpeechAudio:
    model = os.environ.get("TTS_MODEL")
    voice = os.environ.get("TTS_VOICE")
    if not model or not voice or not os.environ.get("GROQ_API_KEY"):
        raise VoiceError("Groq speech configuration is missing.")
    async with AsyncGroq(timeout=30.0, max_retries=0) as client:
        response = await client.audio.speech.create(
            model=model, voice=voice, input=text, response_format="wav"
        )
        audio = await response.read()
    if not audio.startswith(b"RIFF") or audio[8:12] != b"WAVE":
        raise VoiceError("Groq returned invalid speech audio.")
    return SpeechAudio(audio, "audio/wav", "groq")


async def _edge_speech(text: str) -> SpeechAudio:
    voice = os.environ.get("EDGE_TTS_VOICE")
    if not voice:
        raise VoiceError("EDGE_TTS_VOICE is not configured.")
    async with asyncio.timeout(30):
        communicator = edge_tts.Communicate(text, voice)
        audio = b"".join(
            [chunk["data"] async for chunk in communicator.stream() if chunk["type"] == "audio"]
        )
    if not audio:
        raise VoiceError("Edge returned no audio.")
    return SpeechAudio(audio, "audio/mpeg", "edge")


async def synthesize(text: str) -> SpeechAudio:
    spoken = short_spoken_answer(text)
    if not spoken:
        raise VoiceError("There is no answer to speak.")

    provider = os.environ.get("TTS_PROVIDER", "groq").strip().lower()
    if provider == "groq":
        try:
            return await _groq_speech(spoken)
        except (GroqError, VoiceError, TimeoutError, OSError):
            # The fallback receives the same short, redacted answer.
            pass
    elif provider != "edge":
        raise VoiceError("Set TTS_PROVIDER to groq or edge.")

    try:
        return await _edge_speech(spoken)
    except Exception as error:
        raise VoiceError("Speech playback is unavailable. The text answer is still available.") from error


async def run_voice(
    audio: bytes, employee_id: str, *, mime_type: str = "audio/wav",
    conversation: ConversationMemory | None = None,
) -> VoiceTurn:
    load_dotenv(PROJECT_ROOT / ".env")
    question = await transcribe(audio, mime_type=mime_type)
    answer = await run_agent(question, employee_id, conversation=conversation)
    try:
        speech = await synthesize(answer.text)
    except VoiceError:
        speech = None
    return VoiceTurn(redact_pii(question), answer, speech)
