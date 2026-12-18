import unittest
from pathlib import Path
from unittest.mock import AsyncMock, call, patch

from streamlit.testing.v1 import AppTest

from app.agent import AgentAnswer
from app.policy_rag import PolicySource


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
