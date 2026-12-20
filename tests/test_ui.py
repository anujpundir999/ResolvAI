import unittest
from pathlib import Path
from unittest.mock import AsyncMock, call, patch

from streamlit.testing.v1 import AppTest

from app.agent import AgentAnswer
from app.policy_rag import PolicySource
from app.voice import SpeechAudio, VoiceTurn


class ChatInterfaceTests(unittest.TestCase):
    def test_chat_history_and_login_switch(self):
        ui_path = Path(__file__).resolve().parents[1] / "app" / "ui.py"
        answers = [
            AgentAnswer("A policy answer.", (PolicySource("Leave Policy", "Annual leave", "leave.md"),)),
            AgentAnswer("Employee E101\n- Email: [REDACTED_EMAIL]"),
        ]
        with patch("app.agent.run_agent", new_callable=AsyncMock, side_effect=answers) as agent:
            app = AppTest.from_file(str(ui_path)).run(timeout=20)
            self.assertFalse(app.exception)
            self.assertEqual(app.selectbox[0].value, "E102")

            question = "What is the policy? My contact is employee@example.com."
            app.chat_input[0].set_value(question).run()
            self.assertFalse(app.exception)
            self.assertEqual(len(app.chat_message), 2)
            self.assertIn("[REDACTED_EMAIL]", app.chat_message[0].text[0].value)
            self.assertIn("Leave Policy / Annual leave", app.chat_message[1].caption[1].value)
            app.run()
            self.assertEqual(len(app.chat_message), 2)
            agent.assert_awaited_once_with(question, "E102")

            app.selectbox[0].set_value("E105").run()
            self.assertEqual(len(app.chat_message), 0)
            app.chat_input[0].set_value("What is E101's email?").run()
            self.assertEqual(len(app.chat_message), 2)
            self.assertIn("[REDACTED_EMAIL]", app.chat_message[1].markdown[0].value)

            app.selectbox[0].set_value("E102").run()
            self.assertEqual(len(app.chat_message), 0)
            self.assertEqual(agent.await_args_list, [
                call(question, "E102"),
                call("What is E101's email?", "E105"),
            ])

    def test_voice_submission_and_recording_isolation(self):
        ui_path = Path(__file__).resolve().parents[1] / "app" / "ui.py"
        answer = AgentAnswer("Casual: 8")
        turn = VoiceTurn(
            "How many leave days does E102 have left?", answer,
            SpeechAudio(b"RIFFtest-audio", "audio/wav", "groq"),
        )
        with patch("app.voice.run_voice", new_callable=AsyncMock, return_value=turn) as voice:
            app = AppTest.from_file(str(ui_path)).run(timeout=20)
            app.audio_input[0].upload("question.wav", b"RIFFtest-recording").run()
            self.assertFalse(app.button(key="send_recording").disabled)
            app.button(key="send_recording").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(len(app.chat_message), 2)
            self.assertEqual(app.chat_message[0].caption[0].value, "Voice transcript")
            self.assertIn("E102", app.chat_message[0].text[0].value)
            self.assertEqual(app.chat_message[1].markdown[0].value, answer.text)
            self.assertEqual(len(app.get("audio")), 1)
            app.run()
            voice.assert_awaited_once_with(b"RIFFtest-recording", "E102")
            app.selectbox[0].set_value("E105").run()
            self.assertEqual(len(app.chat_message), 0)
            self.assertTrue(app.button(key="send_recording").disabled)

    def test_starter_question_and_new_conversation(self):
        ui_path = Path(__file__).resolve().parents[1] / "app" / "ui.py"
        prompt = "How many leave days do I have left?"
        with patch("app.agent.run_agent", new_callable=AsyncMock,
                   return_value=AgentAnswer("Casual: 8")) as agent:
            app = AppTest.from_file(str(ui_path)).run(timeout=20)
            starter = next(button for button in app.button if button.label == prompt)
            starter.click().run()
            self.assertFalse(app.exception)
            self.assertEqual(len(app.chat_message), 2)
            self.assertIn(prompt, app.chat_message[0].text[0].value)
            agent.assert_awaited_once_with(prompt, "E102")
            app.audio_input[0].upload("question.wav", b"RIFFtest-recording").run()
            self.assertFalse(app.button(key="send_recording").disabled)
            app.button(key="new_conversation").click().run()
            self.assertEqual(len(app.chat_message), 0)
            self.assertTrue(app.button(key="send_recording").disabled)
            self.assertTrue(any(button.label == prompt for button in app.button))
            agent.assert_awaited_once_with(prompt, "E102")
