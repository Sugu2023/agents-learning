"""
Backend for the agent demo UI.

Exposes GET /api/agent?prompt=... as a Server-Sent-Events stream, so the
React frontend gets each [1]..[5]/[SUB-AGENT] line the moment it's produced —
the same live trace you'd see running the CLI script, just rendered in a
browser instead of a terminal.

Run it with:  python3 server.py
"""

import json
import queue
import threading

from flask import Flask, Response, request
from flask_cors import CORS

from agent_core import run_agent

app = Flask(__name__)
CORS(app)  # local dev only — frontend runs on a different port (5173 vs 5001)


def stream_agent_run(prompt: str):
    """Runs run_agent() in a background thread and yields SSE events as
    each log line / the final answer / an error becomes available."""
    q: queue.Queue = queue.Queue()

    def worker():
        try:
            answer = run_agent(prompt, log=lambda line: q.put(("log", line)))
            q.put(("final", answer))
        except Exception as e:
            q.put(("error", str(e)))
        finally:
            q.put(("done", None))

    threading.Thread(target=worker, daemon=True).start()

    while True:
        kind, payload = q.get()
        yield f"data: {json.dumps({'type': kind, 'payload': payload})}\n\n"
        if kind == "done":
            break


@app.route("/api/agent")
def agent_endpoint():
    prompt = request.args.get("prompt", "").strip()
    if not prompt:
        return {"error": "prompt is required"}, 400
    return Response(stream_agent_run(prompt), mimetype="text/event-stream")


@app.route("/api/health")
def health():
    return {"status": "ok"}


if __name__ == "__main__":
    app.run(port=5001, debug=False)
