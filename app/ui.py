import asyncio
from dataclasses import dataclass
from pathlib import Path

import streamlit as st

from app.agent import AgentAnswer, run_agent
from app.pii import redact_pii
from app.voice import SpeechAudio, VoiceError, run_voice

DEMO_EMPLOYEES = ("E101", "E102", "E103", "E104", "E105")


@dataclass(frozen=True)
class ChatMessage:
    role: str
    answer: AgentAnswer
    spoken: bool = False
    speech: SpeechAudio | None = None


def render_message(message: ChatMessage, *, autoplay: bool = False) -> None:
    avatar = None if message.role == "user" else ":material/support_agent:"
    with st.chat_message(message.role, avatar=avatar):
        if message.role == "user":
            if message.spoken:
                st.caption("Voice transcript")
            st.text(message.answer.text)
        else:
            st.markdown(message.answer.text)
        if message.answer.sources:
            with st.container(border=True, gap="xxsmall"):
                st.caption(":material/menu_book: Sources")
                for source in message.answer.sources:
                    st.caption(f"{source.document} / {source.section} ({source.filename})")
        if message.speech:
            st.caption("Spoken reply")
            st.audio(message.speech.data, format=message.speech.mime_type, autoplay=autoplay)
        elif message.role == "assistant" and message.spoken:
            st.caption("Speech playback is unavailable. The text answer is shown above.")


def reset_conversation() -> None:
    st.session_state.messages = []
    st.session_state.recorder_version = st.session_state.get("recorder_version", 0) + 1


def render_welcome() -> str | None:
    with st.container(key="welcome", gap="small"):
        st.header("How can we help today?")
        st.markdown("Ask about company policies, your employee records, or an HR or IT issue.")
        hr, it = st.columns(2, gap="medium")
        selected = None
        with hr:
            with st.container(key="starter-hr", gap="small"):
                st.subheader(":material/badge: HR support")
                for prompt, icon in (
                    ("How many leave days do I have left?", ":material/event_available:"),
                    ("How many days can I work from home?", ":material/home_work:"),
                ):
                    if st.button(prompt, icon=icon, width="stretch", wrap=True):
                        selected = prompt
        with it:
            with st.container(key="starter-it", gap="small"):
                st.subheader(":material/computer: IT support")
                for prompt, icon in (
                    ("How often must I change my password?", ":material/lock:"),
                    ("How do I fix VPN connection problems?", ":material/wifi:"),
                ):
                    if st.button(prompt, icon=icon, width="stretch", wrap=True):
                        selected = prompt
        st.caption(
            "Need to raise an issue? Try “Create an IT ticket for my VPN connection problem.”"
        )
    return selected


def main() -> None:
    st.set_page_config(
        page_title="ResolvAI — HR & IT Helpdesk", page_icon=":material/support_agent:",
        layout="wide",
    )
    st.html(Path(__file__).with_name("ui.css"))

    with st.sidebar:
        st.html("""
            <div class="resolv-brand">
                <div class="resolv-mark" aria-hidden="true">R</div>
                <div>
                    <div class="resolv-brand-name">ResolvAI</div>
                    <div class="resolv-brand-detail">HR &amp; IT helpdesk</div>
                </div>
            </div>
        """)
        st.subheader("Demo login")
        employee_id = st.selectbox(
            "Employee ID",
            DEMO_EMPLOYEES,
            index=1,
            format_func=lambda employee: f"{employee} (HR)" if employee == "E105" else employee,
        )
        st.caption("Switching employees starts a new conversation.")
        new_conversation = st.button(
            "New conversation", key="new_conversation", icon=":material/add_comment:",
            width="stretch",
        )
        st.divider()
        st.markdown("**Your privacy**")
        st.caption("Employee access is role-based. Personal details are redacted in answers.")

    if st.session_state.get("chat_employee") != employee_id or new_conversation:
        st.session_state.chat_employee = employee_id
        reset_conversation()
    elif "recorder_version" not in st.session_state:
        # Existing text-only sessions stored pairs of role and answer.
        st.session_state.messages = [
            ChatMessage(role, answer) for role, answer in st.session_state.messages
        ]
        st.session_state.recorder_version = 1

    with st.container(
        key="helpdesk-heading", horizontal=True, horizontal_alignment="distribute",
        vertical_alignment="center",
    ):
        st.title("Helpdesk")
        with st.container(key="employee-badge", width="content"):
            role = "HR" if employee_id == "E105" else "Employee"
            st.caption(f":material/person: `{employee_id}` · {role}")

    chat = st.container()
    starter_question = None
    with chat:
        welcome = st.empty()
        if not st.session_state.messages:
            with welcome.container():
                starter_question = render_welcome()
        for message in st.session_state.messages:
            render_message(message)

    with st.container(key="voice-panel", gap="small"):
        recorder, send = st.columns([3, 1], vertical_alignment="bottom", gap="medium")
        recording = recorder.audio_input(
            "Record a voice question", sample_rate=16000,
            key=f"recording_{st.session_state.recorder_version}",
        )
        send_recording = send.button(
            "Send recording", key="send_recording", icon=":material/send:",
            type="primary", width="stretch", disabled=recording is None,
        )
        st.caption("Record a question to receive a spoken answer.")
    question = st.chat_input("Ask an HR or IT question") or starter_question
    if send_recording and recording is not None:
        with st.spinner("Transcribing your recording and preparing a reply…"):
            try:
                turn = asyncio.run(run_voice(recording.getvalue(), employee_id))
            except VoiceError as error:
                st.error(str(error))
                return
            except Exception:
                st.error("Voice requests are temporarily unavailable. Please try again.")
                return

        transcript = ChatMessage("user", AgentAnswer(turn.transcript), spoken=True)
        reply = ChatMessage("assistant", turn.answer, spoken=True, speech=turn.speech)
        st.session_state.messages.extend((transcript, reply))
        with chat:
            welcome.empty()
            render_message(transcript)
            render_message(reply, autoplay=True)
    elif question and question.strip():
        user_message = ChatMessage("user", AgentAnswer(redact_pii(question)))
        st.session_state.messages.append(user_message)
        with chat:
            welcome.empty()
            render_message(user_message)

        with st.spinner("Checking your question and finding an answer…"):
            try:
                answer = asyncio.run(run_agent(question, employee_id))
            except Exception:
                answer = AgentAnswer("The helpdesk is temporarily unavailable. Please try again.")

        reply = ChatMessage("assistant", answer)
        st.session_state.messages.append(reply)
        with chat:
            render_message(reply)


if __name__ == "__main__":
    main()
