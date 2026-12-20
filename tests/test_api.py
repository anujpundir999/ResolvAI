import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.agent import AgentAnswer
from app.api import app
from app.policy_rag import PolicySource
from app.voice import SpeechAudio, VoiceTurn


class APITests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_chat_uses_selected_employee_and_redacts_response(self):
        answer = AgentAnswer(
            "Contact demo@example.com.",
            (PolicySource("Leave Policy", "Annual leave", "leave.md"),),
        )
        with patch("app.api.run_agent", new_callable=AsyncMock, return_value=answer) as agent:
            response = self.client.post("/api/chat", json={
                "employee_id": "E105", "question": "Contact employee@example.com."
            })
        self.assertEqual(response.status_code, 200)
        agent.assert_awaited_once_with("Contact employee@example.com.", "E105")
        self.assertEqual(response.json(), {
            "question": "Contact [REDACTED_EMAIL].",
            "answer": {
                "text": "Contact [REDACTED_EMAIL].",
                "sources": [{"document": "Leave Policy", "section": "Annual leave", "filename": "leave.md"}],
            },
        })

    def test_voice_accepts_browser_recording_and_returns_transcript_and_audio(self):
        turn = VoiceTurn(
            "How many leave days does E102 have left?",
            AgentAnswer("Casual: 8"),
            SpeechAudio(b"mp3-data", "audio/mpeg", "edge"),
        )
        with patch("app.api.run_voice", new_callable=AsyncMock, return_value=turn) as voice:
            response = self.client.post(
                "/api/voice?employee_id=E102",
                content=b"webm-data", headers={"Content-Type": "audio/webm;codecs=opus"},
            )
        self.assertEqual(response.status_code, 200)
        voice.assert_awaited_once_with(b"webm-data", "E102", mime_type="audio/webm")
        self.assertEqual(response.json()["question"], turn.transcript)
        self.assertEqual(response.json()["answer"]["text"], "Casual: 8")
        self.assertEqual(response.json()["speech"], {
            "data": "bXAzLWRhdGE=", "mime_type": "audio/mpeg", "provider": "edge",
        })

    def test_invalid_login_and_audio_are_rejected(self):
        with (
            patch("app.api.run_agent", new_callable=AsyncMock) as agent,
            patch("app.api.run_voice", new_callable=AsyncMock) as voice,
            patch("app.api.MAX_AUDIO_BYTES", 4),
        ):
            response = self.client.post("/api/chat", json={
                "employee_id": "E999", "question": "employee@example.com"
            })
            self.assertEqual(response.status_code, 422)
            self.assertNotIn("employee@example.com", response.text)
            response = self.client.post("/api/chat", json={
                "employee_id": "E102", "question": " "
            })
            self.assertEqual(response.status_code, 422)
            for content, mime, expected_status in (
                (b"audio", "audio/webm", 413), (b"", "audio/wav", 422),
                (b"file", "text/plain", 415),
            ):
                response = self.client.post(
                    "/api/voice?employee_id=E102", content=content,
                    headers={"Content-Type": mime},
                )
                self.assertEqual(response.status_code, expected_status)
            agent.assert_not_awaited()
            voice.assert_not_awaited()
