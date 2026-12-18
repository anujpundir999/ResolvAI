import asyncio
from dataclasses import dataclass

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
    with st.chat_message(message.role):
        if message.role == "user":
            if message.spoken:
                st.caption("Voice transcript")
            st.text(message.answer.text)
        else:
            st.markdown(message.answer.text)
        if message.answer.sources:
            st.caption("Sources")
            for source in message.answer.sources:
                st.caption(f"{source.document} / {source.section} ({source.filename})")
        if message.speech:
            st.audio(message.speech.data, format=message.speech.mime_type, autoplay=autoplay)
        elif message.role == "assistant" and message.spoken:
            st.caption("Speech playback is unavailable. The text answer is shown above.")


def main() -> None:
    st.set_page_config(page_title="ResolvAI — HR & IT Helpdesk", layout="centered")
    st.title("ResolvAI")
    st.caption("HR and IT helpdesk")

    with st.sidebar:
        st.header("Demo login")
        employee_id = st.selectbox(
            "Employee ID",
            DEMO_EMPLOYEES,
            index=1,
            format_func=lambda employee: f"{employee} (HR)" if employee == "E105" else employee,
        )
        st.caption("Each login has its own chat. Switching employees starts a new conversation.")

    if st.session_state.get("chat_employee") != employee_id:
        st.session_state.chat_employee = employee_id
        st.session_state.messages = []
        st.session_state.recorder_version = st.session_state.get("recorder_version", 0) + 1
    elif "recorder_version" not in st.session_state:
        # Existing text-only sessions stored pairs of role and answer.
        st.session_state.messages = [
            ChatMessage(role, answer) for role, answer in st.session_state.messages
        ]
        st.session_state.recorder_version = 1

    chat = st.container()
    with chat:
        if not st.session_state.messages:
            st.markdown("Ask about company policies, leave balances, employee details, or IT support.")
        for message in st.session_state.messages:
            render_message(message)

    recording = st.audio_input(
        "Record a voice question", sample_rate=16000,
        key=f"recording_{st.session_state.recorder_version}",
    )
    send_recording = st.button("Send recording", disabled=recording is None)
    question = st.chat_input("Ask a helpdesk question")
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
            render_message(transcript)
            render_message(reply, autoplay=True)
    elif question and question.strip():
        user_message = ChatMessage("user", AgentAnswer(redact_pii(question)))
        st.session_state.messages.append(user_message)
        with chat:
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
