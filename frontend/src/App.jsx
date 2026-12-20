import { useEffect, useRef, useState } from "react";
import { ArrowUpRight, Check, ChevronDown, FileText, Headset, Mic,
  RotateCcw, Square, UserRound, X } from "lucide-react";

const EMPLOYEES = ["E101", "E102", "E103", "E104", "E105"];
const STARTERS = [
  { label: "Check my leave balance", question: "How many leave days do I have left?" },
  { label: "Work from home policy", question: "How many days a week can I work from home?" },
  { label: "VPN connection help", question: "How do I fix VPN connection problems?" },
  { label: "Raise a support ticket", draft: "Create a ticket for " },
];
const AUDIO_TYPES = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4", "audio/webm"];
const MAX_AUDIO_BYTES = 25_000_000;

function Avatar({ user = false }) {
  return (
    <span className={`avatar ${user ? "avatar-user" : "avatar-agent"}`} aria-hidden="true">
      {user ? <UserRound /> : <Headset />}
    </span>
  );
}

function Message({ message, onConfirm, onDecline, busy }) {
  const user = message.role === "user";
  const ticket = !user && /^(HR|IT) support ticket #\S+ created for /.test(message.text);
  return (
    <article className={`message ${user ? "message-user" : "message-agent"}`}>
      <Avatar user={user} />
      <div className="message-content">
        {message.spoken && user && <span className="message-meta"><Mic /> Voice transcript</span>}
        <div className={`bubble${ticket ? " ticket-bubble" : ""}`}>
          {ticket && <span className="ticket-label"><Check /> Ticket created</span>}
          <p>{message.text}</p>
          {!!message.sources?.length && (
            <div className="sources">
              <span className="source-title"><FileText /> Sources</span>
              {message.sources.map((source, index) => (
                <div className="source" key={index}>
                  <div>{source.document}</div>
                  <small>{source.section} · {source.filename}</small>
                </div>
              ))}
            </div>
          )}
          {message.ticketOffer && onConfirm && (
            <div className="ticket-actions">
              <button type="button" disabled={busy} onClick={onConfirm}>Create ticket</button>
              <button type="button" disabled={busy} onClick={onDecline}>No thanks</button>
            </div>
          )}
        </div>
        {message.speech && (
          <audio className="reply-audio" controls autoPlay preload="metadata"
            aria-label="Spoken answer"
            src={`data:${message.speech.mime_type};base64,${message.speech.data}`} />
        )}
        {!user && message.spoken && !message.speech && (
          <span className="message-meta">Speech playback is unavailable</span>
        )}
      </div>
    </article>
  );
}

async function requestAnswer(employee, question, recorded, conversationId) {
  const response = recorded
    ? await fetch(`/api/voice?employee_id=${encodeURIComponent(employee)}&conversation_id=${encodeURIComponent(conversationId)}`, {
        method: "POST",
        headers: { "Content-Type": recorded.blob.type },
        body: recorded.blob,
      })
    : await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ employee_id: employee, question, conversation_id: conversationId }),
      });
  const result = await response.json();
  if (!response.ok) {
    throw new Error(typeof result.detail === "string" ? result.detail : "The request could not be completed.");
  }
  return result;
}

function formatTime(seconds) {
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

export default function App() {
  const [employee, setEmployee] = useState("E102");
  const [messages, setMessages] = useState([]);
  const [draft, setDraft] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [recordPhase, setRecordPhase] = useState("idle");
  const [recorded, setRecorded] = useState(null);
  const [elapsed, setElapsed] = useState(0);
  const recorderRef = useRef(null);
  const streamRef = useRef(null);
  const recordingUrl = useRef(null);
  const sendingRef = useRef(false);
  const nextId = useRef(0);
  const inputRef = useRef(null);
  const conversationRef = useRef(null);
  const [conversationId, setConversationId] = useState(() => crypto.randomUUID());
  const recording = recordPhase === "recording";
  const preparing = recordPhase === "starting" || recordPhase === "stopping";
  const busy = pending || recording || preparing;

  useEffect(() => {
    const container = conversationRef.current;
    if (container) container.scrollTop = container.scrollHeight;
  }, [messages, pending]);

  useEffect(() => {
    if (!recording) return;
    const start = Date.now();
    const timer = setInterval(() => setElapsed(Math.floor((Date.now() - start) / 1000)), 250);
    return () => clearInterval(timer);
  }, [recording]);

  useEffect(() => () => {
    if (recorderRef.current?.state === "recording") {
      recorderRef.current.onstop = null;
      recorderRef.current.stop();
    }
    streamRef.current?.getTracks().forEach((track) => track.stop());
    if (recordingUrl.current) URL.revokeObjectURL(recordingUrl.current);
  }, []);

  function discardRecording() {
    if (recordingUrl.current) URL.revokeObjectURL(recordingUrl.current);
    recordingUrl.current = null;
    setRecorded(null);
    setElapsed(0);
  }

  function resetConversation(newEmployee = employee) {
    if (busy || sendingRef.current) return;
    setEmployee(newEmployee);
    setConversationId(crypto.randomUUID());
    setMessages([]);
    setDraft("");
    setError("");
    discardRecording();
    inputRef.current?.focus();
  }

  async function send(question = draft, clip = recorded) {
    const text = question.trim();
    if (busy || sendingRef.current || (!text && !clip)) return;
    sendingRef.current = true;
    setPending(true);
    setError("");
    try {
      const result = await requestAnswer(employee, text, clip, conversationId);
      setMessages((previous) => [...previous,
        { id: ++nextId.current, role: "user", text: result.question, spoken: !!clip },
        { id: ++nextId.current, role: "assistant", text: result.answer.text,
          sources: result.answer.sources, spoken: !!clip, speech: result.speech,
          ticketOffer: result.answer.ticket_offer },
      ]);
      setDraft("");
      discardRecording();
    } catch (err) {
      setError(err instanceof Error && err.message !== "Failed to fetch"
        ? err.message : "The reply could not be confirmed. Check with the helpdesk before retrying.");
    } finally {
      setPending(false);
      sendingRef.current = false;
    }
  }

  function useStarter(starter) {
    if (busy || recorded) return;
    if (starter.draft) {
      setDraft(starter.draft);
      inputRef.current?.focus();
      return;
    }
    void send(starter.question, null);
  }

  async function toggleRecording() {
    if (recording) {
      if (recorderRef.current?.state === "recording") {
        setRecordPhase("stopping");
        recorderRef.current.stop();
      }
      return;
    }
    if (busy || recorded || draft.trim()) return;
    setError("");
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
      setError("Microphone access is unavailable in this browser.");
      return;
    }
    const mimeType = AUDIO_TYPES.find((type) => MediaRecorder.isTypeSupported(type));
    if (!mimeType) {
      setError("This browser does not support a compatible recording format.");
      return;
    }
    setRecordPhase("starting");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      const recorder = new MediaRecorder(stream, { mimeType });
      const chunks = [];
      recorderRef.current = recorder;
      recorder.ondataavailable = (event) => {
        if (event.data.size) chunks.push(event.data);
      };
      recorder.onstop = () => {
        stream.getTracks().forEach((track) => track.stop());
        streamRef.current = null;
        setRecordPhase("idle");
        const blob = new Blob(chunks, { type: recorder.mimeType || mimeType });
        if (!blob.size || blob.size > MAX_AUDIO_BYTES) {
          setError("Record a question shorter than 25 MB.");
          return;
        }
        recordingUrl.current = URL.createObjectURL(blob);
        setRecorded({ blob, url: recordingUrl.current });
      };
      recorder.onerror = () => {
        stream.getTracks().forEach((track) => track.stop());
        recorder.onstop = null;
        streamRef.current = null;
        setRecordPhase("idle");
        setError("Recording failed. Try again.");
      };
      setElapsed(0);
      recorder.start();
      setRecordPhase("recording");
    } catch {
      streamRef.current?.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
      setRecordPhase("idle");
      setError("Microphone access was denied or is unavailable.");
    }
  }

  function submit(event) {
    event.preventDefault();
    void send();
  }

  return (
    <main className="workspace">
      <section className="chat-window" aria-label="ResolvAI helpdesk">
        <header className="chat-header">
          <div className="identity">
            <Avatar />
            <div>
              <h1>ResolvAI</h1>
              <span>HR &amp; IT helpdesk</span>
            </div>
          </div>
          <div className="header-actions">
            <label className="employee-control">
              <span>Demo login</span>
              <span className="select-wrap">
                <select aria-label="Demo employee" value={employee} disabled={busy}
                  onChange={(event) => resetConversation(event.target.value)}>
                  {EMPLOYEES.map((id) => (
                    <option key={id} value={id}>{id}{id === "E105" ? " · HR" : ""}</option>
                  ))}
                </select>
                <ChevronDown aria-hidden="true" />
              </span>
            </label>
            <button className="icon-button reset-button" type="button" title="New conversation"
              aria-label="New conversation" disabled={busy} onClick={() => resetConversation()}>
              <RotateCcw />
            </button>
          </div>
        </header>

        <div className="conversation" ref={conversationRef} role="log" aria-label="Conversation"
          aria-live="polite">
          <article className="message message-agent introduction">
            <Avatar />
            <div className="message-content">
              <div className="bubble">
                <p>Hi, I’m your ResolvAI helpdesk. Ask me about company policies, your employee records, or an HR or IT issue.</p>
              </div>
              {messages.length === 0 && (
                <div className="starters" aria-label="Suggested questions">
                  {STARTERS.map((starter) => (
                    <button key={starter.label} type="button" disabled={busy || !!recorded}
                      onClick={() => useStarter(starter)}>
                      {starter.label}<ArrowUpRight aria-hidden="true" />
                    </button>
                  ))}
                </div>
              )}
            </div>
          </article>
          {messages.map((message, index) => (
            <Message key={message.id} message={message} busy={busy || !!recorded}
              onConfirm={index === messages.length - 1 ? () => void send("Yes, create a ticket", null) : undefined}
              onDecline={() => void send("No thanks", null)} />
          ))}
          {pending && (
            <div className="message message-agent" role="status">
              <Avatar />
              <div className="bubble pending"> {recorded ? "Processing your recording…" : "Checking your question…"} </div>
            </div>
          )}
        </div>

        <div className="composer-area">
          {error && <div className="error" role="alert">{error}</div>}
          <form className="composer" onSubmit={submit}>
            {recorded ? (
              <div className="recorded-preview">
                <audio controls src={recorded.url} aria-label="Review your recording" />
                <button className="icon-button" type="button" title="Discard recording"
                  aria-label="Discard recording" disabled={pending} onClick={discardRecording}>
                  <X />
                </button>
              </div>
            ) : recording || preparing ? (
              <div className="recording-display" role="status">
                <span className={`record-dot ${recording ? "active" : ""}`} />
                {recording ? `Recording ${formatTime(elapsed)}` : "Preparing recording…"}
              </div>
            ) : (
              <textarea ref={inputRef} value={draft} rows={2} maxLength={8000}
                aria-label="Type message" placeholder="Type a message"
                disabled={pending} onChange={(event) => setDraft(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                    event.preventDefault();
                    void send();
                  }
                }} />
            )}
            <div className="composer-actions">
              <button className={`voice-button ${recording ? "is-recording" : ""}`}
                type="button" aria-label={recording ? "Stop recording" : "Record a voice question"}
                title={recording ? "Stop recording" : "Record a voice question"}
                disabled={pending || preparing || !!recorded || !!draft.trim()}
                onClick={toggleRecording}>
                {recording ? <Square /> : <Mic />}
                <span>{recording ? "Stop" : "Voice"}</span>
              </button>
              <button className="send-button" type="submit"
                disabled={busy || (!draft.trim() && !recorded)}>
                {pending ? "Sending…" : "Send"}
              </button>
            </div>
          </form>
          <p className="composer-note">Demo workspace · Personal details are redacted</p>
        </div>
      </section>
    </main>
  );
}
