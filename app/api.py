"""Same-origin HTTP interface for the React helpdesk."""

import base64
from dataclasses import asdict
from typing import Literal
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.agent import AgentAnswer, run_agent
from app.conversation import ConversationStore
from app.ingest_policies import PROJECT_ROOT
from app.pii import redact_pii
from app.voice import AUDIO_EXTENSIONS, MAX_AUDIO_BYTES, VoiceError, run_voice

DemoEmployee = Literal["E101", "E102", "E103", "E104", "E105"]

app = FastAPI(title="ResolvAI")
conversations = ConversationStore()


class Question(BaseModel):
    employee_id: DemoEmployee
    question: str = Field(min_length=1, max_length=8000)
    conversation_id: UUID | None = None


def answer_payload(answer: AgentAnswer) -> dict:
    payload = {
        "text": redact_pii(answer.text),
        "sources": [asdict(source.redacted()) for source in answer.sources],
    }
    if answer.ticket_offer:
        payload["ticket_offer"] = True
    return payload


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, error: RequestValidationError) -> JSONResponse:
    # Validation errors must not echo raw employee questions back to the browser.
    return JSONResponse({"detail": "Select a demo employee and enter a valid question."}, status_code=422)


@app.get("/api/health")
async def health() -> dict:
    return {"status": "ok"}


@app.post("/api/chat")
async def chat(body: Question) -> dict:
    question = body.question.strip()
    if not question:
        raise HTTPException(422, "Enter a question.")
    try:
        async with conversations.session(body.employee_id, body.conversation_id) as memory:
            answer = await run_agent(question, body.employee_id, conversation=memory)
    except Exception:
        raise HTTPException(503, "The helpdesk is temporarily unavailable. Please try again.") from None
    return {"question": redact_pii(question), "answer": answer_payload(answer)}


@app.post("/api/voice")
async def voice(request: Request, employee_id: DemoEmployee, conversation_id: UUID | None = None) -> dict:
    mime_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if mime_type not in AUDIO_EXTENSIONS:
        raise HTTPException(415, "This recording format is unsupported.")
    audio = bytearray()
    async for chunk in request.stream():
        if len(audio) + len(chunk) > MAX_AUDIO_BYTES:
            raise HTTPException(413, "Record a question shorter than 25 MB.")
        audio.extend(chunk)
    if not audio:
        raise HTTPException(422, "Record a question first.")
    try:
        async with conversations.session(employee_id, conversation_id) as memory:
            turn = await run_voice(bytes(audio), employee_id, mime_type=mime_type, conversation=memory)
    except VoiceError as error:
        raise HTTPException(422, str(error)) from None
    except Exception:
        raise HTTPException(503, "Voice requests are temporarily unavailable.") from None
    speech = None
    if turn.speech:
        speech = {
            "data": base64.b64encode(turn.speech.data).decode("ascii"),
            "mime_type": turn.speech.mime_type,
            "provider": turn.speech.provider,
        }
    return {
        "question": redact_pii(turn.transcript),
        "answer": answer_payload(turn.answer),
        "speech": speech,
    }


frontend = PROJECT_ROOT / "frontend" / "dist"
if frontend.is_dir():
    app.mount("/", StaticFiles(directory=frontend, html=True), name="frontend")
