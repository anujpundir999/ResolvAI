import asyncio
import unittest
from unittest.mock import AsyncMock, Mock, patch

from mcp.types import CallToolResult

from app.agent import AgentAnswer, AgentContext, _output_guard, agent_graph
from app.guardrails import GuardDecision
from app.pii import redact_pii
from app.policy_rag import PolicySource


class PIIRedactionTests(unittest.TestCase):
    def test_email_patterns(self):
        for value in ("employee@example.com", "Employee+tag@sub.example.com"):
            with self.subTest(value=value):
                self.assertEqual(redact_pii(f"Email: {value}."), "Email: [REDACTED_EMAIL].")

    def test_phone_patterns(self):
        for value in (
            "+91-90000-00101", "+919000000101", "9000000101", "90000 00101",
            "91 90000 00101", "011-23456789", "(202) 555-0199", "+44 20 1234 5678",
        ):
            with self.subTest(value=value):
                self.assertEqual(redact_pii(f"Phone: {value}."), "Phone: [REDACTED_PHONE].")

    def test_aadhaar_patterns(self):
        for value in ("123456789012", "1234 5678 9012", "1234-5678-9012"):
            with self.subTest(value=value):
                self.assertEqual(redact_pii(f"Aadhaar: {value}."), "Aadhaar: [REDACTED_AADHAAR].")

    def test_pan_patterns(self):
        for value in ("ABCDE1234F", "abcde1234f"):
            with self.subTest(value=value):
                self.assertEqual(redact_pii(f"PAN: {value}."), "PAN: [REDACTED_PAN].")

    def test_exact_helpdesk_contacts_are_preserved(self):
        contacts = (
            "hr.helpdesk@example.com", "IT.HELPDESK@EXAMPLE.COM",
            "+1-202-555-0142", "+1 (202) 555-0142", "202-555-0142", "0012025550142",
        )
        for contact in contacts:
            with self.subTest(contact=contact):
                text = f"Contact {contact}. 8 days remaining."
                self.assertEqual(redact_pii(text), text)

    def test_lookalike_contacts_are_redacted(self):
        for value, expected in (
            ("other.it.helpdesk@example.com", "[REDACTED_EMAIL]"),
            ("it.helpdesk@example.com.evil.test", "[REDACTED_EMAIL]"),
            ("hr.helpdesk+person@example.com", "[REDACTED_EMAIL]"),
            ("+1-202-555-0143", "[REDACTED_PHONE]"),
            ("+2025550142", "[REDACTED_PHONE]"),
        ):
            with self.subTest(value=value):
                self.assertEqual(redact_pii(value), expected)

    def test_mixed_identifiers_and_non_pii(self):
        text = (
            "E102 has 8 casual days. Email employee@example.com, "
            "phone +91 90000 00101. Aadhaar 1234 5678 9012, PAN ABCDE1234F."
        )
        expected = (
            "E102 has 8 casual days. Email [REDACTED_EMAIL], "
            "phone [REDACTED_PHONE]. Aadhaar [REDACTED_AADHAAR], PAN [REDACTED_PAN]."
        )
        self.assertEqual(redact_pii(text), expected)
        self.assertEqual(redact_pii(expected), expected)

    def test_output_guard_redacts_citation_metadata(self):
        answer = AgentAnswer(
            "PAN ABCDE1234F",
            (PolicySource("Policy employee@example.com", "Phone 9000000101", "1234-5678-9012.md"),),
        )
        result = asyncio.run(_output_guard({"answer": answer}))["answer"]
        self.assertEqual(result.text, "PAN [REDACTED_PAN]")
        self.assertEqual(result.sources, (
            PolicySource("Policy [REDACTED_EMAIL]", "Phone [REDACTED_PHONE]", "[REDACTED_AADHAAR].md"),
        ))

    def test_hr_profile_answer_is_redacted_by_graph(self):
        session = Mock(call_tool=AsyncMock(side_effect=[
            CallToolResult(content=[], structuredContent={"id": "E105", "role": "hr"}),
            CallToolResult(content=[], structuredContent={
                "id": "E101", "name": "Demo Employee", "email": "employee@example.com",
                "phone": "+91-90000-00101", "department": "Engineering", "role": "employee",
            }),
        ]))
        with patch("app.agent.check_input", new_callable=AsyncMock, return_value=GuardDecision.ALLOW):
            result = asyncio.run(agent_graph.ainvoke(
                {"question": "What is E101's email and phone?", "login_id": "E105"},
                context=AgentContext(session),
            ))
        self.assertIn("Email: [REDACTED_EMAIL]", result["answer"].text)
        self.assertIn("Phone: [REDACTED_PHONE]", result["answer"].text)
        self.assertNotIn("employee@example.com", result["answer"].text)
        self.assertNotIn("+91-90000-00101", result["answer"].text)
