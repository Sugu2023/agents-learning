import { useEffect, useRef, useState } from "react";
import "./App.css";

const API_BASE = "http://localhost:5001";

const EXAMPLE_PROMPTS = [
  {
    label: "Simple (no sub-agent)",
    text: "What's the weather in Chennai?",
  },
  {
    label: "Delegates to sub-agent",
    text: "I'm planning a trip to Chennai with a budget of $500. What's the weather like there, how much is $500 in Indian Rupees, and how much should I set aside as a 20% emergency buffer in rupees?",
  },
  {
    label: "1. Save a memory",
    text: "Remember that I am vegetarian and I always want temperatures in Celsius, not Fahrenheit.",
  },
  {
    label: "2. Recall it later",
    text: "What do you know about my food and temperature preferences? Also, what's the weather in Chennai?",
  },
];

function LogLine({ text }) {
  let variant = "step";
  if (text.includes("[SUB-AGENT]")) variant = "subagent";
  else if (text.includes("[MAIN AGENT]")) variant = "main";
  else if (text.startsWith("[1]")) variant = "prompt";
  else if (text.trim().startsWith("->")) variant = "note";

  return <div className={`log-line log-${variant}`}>{text}</div>;
}

export default function App() {
  const [prompt, setPrompt] = useState("");
  const [logs, setLogs] = useState([]);
  const [finalAnswer, setFinalAnswer] = useState(null);
  const [error, setError] = useState(null);
  const [running, setRunning] = useState(false);

  const esRef = useRef(null);
  const consoleRef = useRef(null);

  useEffect(() => {
    if (consoleRef.current) {
      consoleRef.current.scrollTop = consoleRef.current.scrollHeight;
    }
  }, [logs]);

  useEffect(() => {
    return () => esRef.current?.close();
  }, []);

  function runAgent(promptText) {
    const trimmed = promptText.trim();
    if (!trimmed || running) return;

    esRef.current?.close();
    setLogs([]);
    setFinalAnswer(null);
    setError(null);
    setRunning(true);

    const url = `${API_BASE}/api/agent?prompt=${encodeURIComponent(trimmed)}`;
    const es = new EventSource(url);
    esRef.current = es;

    es.onmessage = (event) => {
      const msg = JSON.parse(event.data);
      if (msg.type === "log") {
        setLogs((prev) => [...prev, msg.payload]);
      } else if (msg.type === "final") {
        setFinalAnswer(msg.payload);
      } else if (msg.type === "error") {
        setError(msg.payload);
      } else if (msg.type === "done") {
        es.close();
        setRunning(false);
      }
    };

    es.onerror = () => {
      setError("Connection lost — is the backend running on :5001? (python3 server.py)");
      es.close();
      setRunning(false);
    };
  }

  function handleSubmit(e) {
    e.preventDefault();
    runAgent(prompt);
  }

  return (
    <div className="page">
      <header className="header">
        <h1>Trip Planner</h1>
        <p className="subtitle">
          Trip Planner agent (weather, calculator, long-term memory) with a
          delegated Budget Sub-Agent (currency conversion, calculator)
        </p>
      </header>

      <form className="prompt-form" onSubmit={handleSubmit}>
        <input
          type="text"
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          placeholder="Ask the agent something..."
          disabled={running}
        />
        <button type="submit" disabled={running || !prompt.trim()}>
          {running ? "Running..." : "Run Agent"}
        </button>
      </form>

      <div className="examples">
        {EXAMPLE_PROMPTS.map((ex) => (
          <button
            key={ex.label}
            type="button"
            className="chip"
            disabled={running}
            onClick={() => {
              setPrompt(ex.text);
              runAgent(ex.text);
            }}
          >
            {ex.label}
          </button>
        ))}
      </div>

      {error && <div className="error-banner">{error}</div>}

      <div className="console" ref={consoleRef}>
        {logs.length === 0 && !running && (
          <div className="console-placeholder">
            Trace of the agent's reasoning will appear here — each tool call,
            each sub-agent step, live as it happens.
          </div>
        )}
        {logs.map((line, i) => (
          <LogLine key={i} text={line} />
        ))}
        {running && logs.length > 0 && <div className="cursor">▊</div>}
      </div>

      {finalAnswer && (
        <div className="final-answer">
          <div className="final-answer-label">Final Answer</div>
          <div className="final-answer-text">{finalAnswer}</div>
        </div>
      )}
    </div>
  );
}
