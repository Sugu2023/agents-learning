"""
Shared agent + sub-agent logic — used by both the CLI demo (gemini_multiagent.py)
and the web backend (server.py).

Every step emits a line through `log(...)` instead of print() directly, so the
exact same trace you saw in the terminal can also be streamed to a browser.
"""

import json
import os
from datetime import datetime
from pathlib import Path

from google import genai

MODEL = "gemini-3.5-flash"


def load_dotenv(path: str = ".env") -> None:
    env_file = Path(path)
    if not env_file.exists():
        return
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())


load_dotenv()
client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])


# ===========================================================================
# SUB-AGENT — "Budget & Currency Specialist"
# ===========================================================================

SUBAGENT_PERSONA = (
    "You are a Budget & Currency Specialist sub-agent. You only handle "
    "currency conversion and budget-percentage math. Be precise and concise. "
    "Always show the converted amount and any requested percentage clearly."
)


def convert_currency(usd_amount: float, target_currency: str) -> str:
    fake_rates = {"INR": 88.0, "EUR": 0.92, "GBP": 0.79}
    rate = fake_rates.get(target_currency.upper())
    if rate is None:
        return f"Error: no rate available for {target_currency}"
    converted = round(usd_amount * rate, 2)
    return f"{usd_amount} USD = {converted} {target_currency.upper()} (rate: {rate})"


def calculator(expression: str) -> str:
    allowed = set("0123456789+-*/(). ")
    if not set(expression) <= allowed:
        return "Error: expression contains disallowed characters"
    try:
        return str(eval(expression, {"__builtins__": {}}))
    except Exception as e:
        return f"Error: {e}"


SUBAGENT_TOOL_DECLARATIONS = [
    {
        "type": "function",
        "name": "convert_currency",
        "description": "Convert a USD amount into another currency.",
        "parameters": {
            "type": "object",
            "properties": {
                "usd_amount": {"type": "number"},
                "target_currency": {"type": "string", "description": "e.g. 'INR', 'EUR', 'GBP'"},
            },
            "required": ["usd_amount", "target_currency"],
        },
    },
    {
        "type": "function",
        "name": "calculator",
        "description": "Evaluate a basic arithmetic expression.",
        "parameters": {
            "type": "object",
            "properties": {"expression": {"type": "string"}},
            "required": ["expression"],
        },
    },
]

SUBAGENT_FUNCTIONS = {
    "convert_currency": convert_currency,
    "calculator": calculator,
}


def run_subagent(task: str, log) -> str:
    log(f"        [SUB-AGENT] received task: {task!r}")

    interaction = client.interactions.create(
        model=MODEL,
        input=f"{SUBAGENT_PERSONA}\n\nTask: {task}",
        tools=SUBAGENT_TOOL_DECLARATIONS,
    )

    while True:
        call_steps = [s for s in interaction.steps if s.type == "function_call"]
        if not call_steps:
            log(f"        [SUB-AGENT] done -> {interaction.output_text!r}")
            return interaction.output_text

        function_results = []
        for step in call_steps:
            log(f"        [SUB-AGENT] tool call: {step.name}({json.dumps(step.arguments)})")
            fn = SUBAGENT_FUNCTIONS[step.name]
            result = fn(**step.arguments)
            log(f"        [SUB-AGENT] tool result: {result!r}")
            function_results.append({
                "type": "function_result",
                "name": step.name,
                "call_id": step.id,
                "result": [{"type": "text", "text": json.dumps(result)}],
            })

        interaction = client.interactions.create(
            model=MODEL,
            input=function_results,
            tools=SUBAGENT_TOOL_DECLARATIONS,
            previous_interaction_id=interaction.id,
        )


# ===========================================================================
# MAIN AGENT — "Trip Planner"
# ===========================================================================

# ---------------------------------------------------------------------------
# Long-term memory — a minimal, explicit (tool-based) implementation.
#
# Unlike previous_interaction_id (which only lasts one conversation), facts
# saved here persist in a JSON file on disk, so they survive across
# completely separate agent runs. The agent decides for itself when
# something is worth saving or worth checking, by choosing to call these
# tools — same as it decides to call get_weather.
#
# Kept deliberately simple for a demo: one flat file, no per-user keying, no
# semantic search. A production version would key facts by user/session id
# and swap load/save for a real database or vector store.
# ---------------------------------------------------------------------------

MEMORY_FILE = Path("memory.json")


def _load_memory() -> list:
    if not MEMORY_FILE.exists():
        return []
    return json.loads(MEMORY_FILE.read_text())


def remember_fact(fact: str) -> str:
    facts = _load_memory()
    facts.append({"fact": fact, "saved_at": datetime.now().isoformat(timespec="seconds")})
    MEMORY_FILE.write_text(json.dumps(facts, indent=2))
    return f"Saved to long-term memory: {fact!r}"


def recall_facts() -> str:
    facts = _load_memory()
    if not facts:
        return "No facts have been saved yet."
    lines = [f"- {f['fact']} (saved {f['saved_at']})" for f in facts]
    return "Facts remembered about this user:\n" + "\n".join(lines)


def get_weather(location: str) -> str:
    fake_db = {
        "paris": "18°C, cloudy",
        "chennai": "34°C, sunny",
        "london": "15°C, rainy",
    }
    return fake_db.get(location.lower(), "No weather data for {location}")


MAIN_TOOL_DECLARATIONS = [
    {
        "type": "function",
        "name": "get_weather",
        "description": "Get the current weather for a city.",
        "parameters": {
            "type": "object",
            "properties": {"location": {"type": "string"}},
            "required": ["location"],
        },
    },
    {
        "type": "function",
        "name": "calculator",
        "description": "Evaluate a basic arithmetic expression.",
        "parameters": {
            "type": "object",
            "properties": {"expression": {"type": "string"}},
            "required": ["expression"],
        },
    },
    {
        "type": "function",
        "name": "consult_budget_subagent",
        "description": (
            "Delegate any currency conversion or trip-budget percentage "
            "question to a specialist sub-agent. Pass a clear natural-"
            "language task; it will reason through it and return a final "
            "answer, including doing its own conversions/math as needed."
        ),
        "parameters": {
            "type": "object",
            "properties": {"task": {"type": "string"}},
            "required": ["task"],
        },
    },
    {
        "type": "function",
        "name": "remember_fact",
        "description": (
            "Save an important fact or preference the user shares, so it can "
            "be recalled in future, SEPARATE conversations (e.g. dietary "
            "preferences, unit preferences, recurring trip details). Call "
            "this whenever the user shares something worth remembering "
            "long-term."
        ),
        "parameters": {
            "type": "object",
            "properties": {"fact": {"type": "string"}},
            "required": ["fact"],
        },
    },
    {
        "type": "function",
        "name": "recall_facts",
        "description": (
            "Retrieve facts and preferences saved about this user from "
            "earlier, separate conversations. Call this if past context "
            "might be relevant before answering."
        ),
        "parameters": {"type": "object", "properties": {}},
    },
]


def execute_main_tool(name: str, args: dict, log) -> str:
    if name == "get_weather":
        return get_weather(**args)
    if name == "calculator":
        return calculator(**args)
    if name == "consult_budget_subagent":
        return run_subagent(args["task"], log)
    if name == "remember_fact":
        return remember_fact(**args)
    if name == "recall_facts":
        return recall_facts()
    return f"Error: unknown tool '{name}'"


def run_agent(user_prompt: str, log=print) -> str:
    """Runs the main agent loop, emitting each step via log(line)."""
    log(f"[1] USER PROMPT: {user_prompt!r}")

    log(f"[2] [MAIN AGENT] Sending request #1 to Gemini "
        f"({len(MAIN_TOOL_DECLARATIONS)} tools available)...")

    interaction = client.interactions.create(
        model=MODEL,
        input=user_prompt,
        tools=MAIN_TOOL_DECLARATIONS,
    )

    turn = 1
    while True:
        call_steps = [s for s in interaction.steps if s.type == "function_call"]
        if not call_steps:
            log(f"[5] [MAIN AGENT] final answer, no more tools needed.")
            return interaction.output_text

        function_results = []
        for step in call_steps:
            log(f"[3] [MAIN AGENT] requested tool call: "
                f"{step.name}({json.dumps(step.arguments)})")

            if step.name == "consult_budget_subagent":
                log("    -> this tool delegates to a SUB-AGENT, not a plain function")

            result = execute_main_tool(step.name, step.arguments, log)
            log(f"[4] [MAIN AGENT] tool result: {result!r}")

            function_results.append({
                "type": "function_result",
                "name": step.name,
                "call_id": step.id,
                "result": [{"type": "text", "text": json.dumps(result)}],
            })

        turn += 1
        log(f"[2] [MAIN AGENT] Sending request #{turn} to Gemini "
            f"(with {len(function_results)} tool result(s))...")
        interaction = client.interactions.create(
            model=MODEL,
            input=function_results,
            tools=MAIN_TOOL_DECLARATIONS,
            previous_interaction_id=interaction.id,
        )
