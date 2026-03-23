#!/usr/bin/env python3
"""
Lightweight MCP HTTP wrapper for python-jobspy.
Pure Python, no Rust deps. Runs on any standard Linux/VPS.

Start: python mcp_jobspy_server.py
Default port: 8765
"""

from flask import Flask, request, Response, stream_with_context
import json
import queue
import uuid
import threading
import os
import sys

try:
    from jobspy import scrape_jobs
except ImportError:
    raise SystemExit("python-jobspy not installed. Run: pip install python-jobspy")

app = Flask(__name__)

sessions: dict[str, queue.Queue] = {}
sessions_lock = threading.Lock()

TOOLS = [
    {
        "name": "search_jobs",
        "description": (
            "Search for job listings across LinkedIn, Indeed, Glassdoor, "
            "ZipRecruiter, and Google Jobs using python-jobspy."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "search_term": {
                    "type": "string",
                    "description": "Job title or keywords (e.g. 'Software Engineer', 'Data Analyst')"
                },
                "location": {
                    "type": "string",
                    "description": "City, state, or country (e.g. 'Berlin', 'Remote')"
                },
                "site_name": {
                    "type": "array",
                    "items": {
                        "type": "string",
                        "enum": ["linkedin", "indeed", "glassdoor", "zip_recruiter", "google"]
                    },
                    "description": "Job boards to search. Defaults to linkedin + indeed."
                },
                "results_wanted": {
                    "type": "integer",
                    "description": "Max results per site (default: 15)"
                },
                "remote": {
                    "type": "boolean",
                    "description": "Filter for remote jobs only"
                },
                "hours_old": {
                    "type": "integer",
                    "description": "Only return jobs posted within this many hours (default: 72)"
                },
                "easy_apply": {
                    "type": "boolean",
                    "description": "Filter for Easy Apply / Quick Apply listings"
                }
            },
            "required": ["search_term"]
        }
    }
]


def build_response(req_id, result=None, error=None):
    resp = {"jsonrpc": "2.0", "id": req_id}
    if error:
        resp["error"] = error
    else:
        resp["result"] = result
    return resp


def handle_rpc(data: dict) -> dict:
    method = data.get("method", "")
    req_id = data.get("id")
    params = data.get("params", {})

    if method == "initialize":
        return build_response(req_id, {
            "protocolVersion": "2024-11-05",
            "serverInfo": {"name": "jobspy-mcp-wrapper", "version": "1.0.0"},
            "capabilities": {"tools": {}}
        })

    if method == "notifications/initialized":
        return None

    if method == "tools/list":
        return build_response(req_id, {"tools": TOOLS})

    if method == "tools/call":
        tool_name = params.get("name")
        args = params.get("arguments", {})

        if tool_name != "search_jobs":
            return build_response(req_id, error={
                "code": -32601,
                "message": f"Unknown tool: {tool_name}"
            })

        try:
            df = scrape_jobs(
                site_name=args.get("site_name", ["linkedin", "indeed"]),
                search_term=args["search_term"],
                location=args.get("location", ""),
                results_wanted=args.get("results_wanted", 15),
                is_remote=args.get("remote", False),
                hours_old=args.get("hours_old", 72),
                easy_apply=args.get("easy_apply", None)
            )

            jobs = []
            for _, row in df.iterrows():
                salary = ""
                if row.get("min_amount") and str(row["min_amount"]) != "nan":
                    salary = f"{row['min_amount']} - {row.get('max_amount', '?')} {row.get('currency', '')}"

                desc = row.get("description", "") or ""
                jobs.append({
                    "title": row.get("title", ""),
                    "company": row.get("company", ""),
                    "location": row.get("location", ""),
                    "site": row.get("site", ""),
                    "job_url": row.get("job_url", ""),
                    "apply_url": row.get("job_url_direct", row.get("job_url", "")),
                    "source": row.get("site", ""),
                    "date_posted": str(row.get("date_posted", "")),
                    "salary": salary,
                    "description": desc[:600] + ("..." if len(desc) > 600 else "")
                })

            return build_response(req_id, {
                "content": [{
                    "type": "text",
                    "text": json.dumps({"total": len(jobs), "jobs": jobs}, indent=2)
                }]
            })

        except Exception as exc:
            return build_response(req_id, error={
                "code": -32000,
                "message": str(exc)
            })

    return build_response(req_id, error={"code": -32601, "message": f"Method not found: {method}"})


@app.route("/health")
def health():
    return {"status": "ok"}


@app.route("/sse")
def sse_endpoint():
    """MCP SSE transport — client connects here first."""
    session_id = str(uuid.uuid4())
    q: queue.Queue = queue.Queue()

    with sessions_lock:
        sessions[session_id] = q

    def generate():
        post_url = f"/messages?session_id={session_id}"
        yield f"event: endpoint\ndata: {json.dumps(post_url)}\n\n"

        try:
            while True:
                try:
                    msg = q.get(timeout=25)
                    if msg is None:
                        break
                    yield f"data: {json.dumps(msg)}\n\n"
                except queue.Empty:
                    yield ": ping\n\n"
        finally:
            with sessions_lock:
                sessions.pop(session_id, None)

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    )


@app.route("/messages", methods=["POST"])
def messages_endpoint():
    """MCP message receiver — client posts JSON-RPC here."""
    session_id = request.args.get("session_id")
    data = request.get_json(force=True, silent=True) or {}

    response = handle_rpc(data)

    if response is None:
        return "", 204

    with sessions_lock:
        q = sessions.get(session_id)

        if q:
            q.put(response)
            return "", 202

    return Response(json.dumps(response), mimetype="application/json")


if __name__ == "__main__":
    port = int(os.environ.get("PORT") or (sys.argv[1] if len(sys.argv) > 1 else 8765))
    print(f"JobSpy MCP wrapper running on port {port}")
    app.run(host="0.0.0.0", port=port, debug=False, threaded=True)
