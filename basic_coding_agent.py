#!/usr/bin/env python3
"""
basic-coding-agent — A minimal coding agent in a single file.

No external dependencies. Works with any OpenAI-compatible API provider.
Uses only the Python standard library for HTTP requests (urllib).

How it works:
1. You give it a task (via CLI arg or stdin).
2. It sends the task + system prompt to an LLM via the OpenAI chat completions API.
3. If the LLM responds with tool calls, it executes them and sends the results back.
4. This repeats until the LLM calls task_done or the max turn limit is hit.

The agent loop is:  user task  →  LLM  →  tool calls  →  results  →  LLM  →  ...  →  done
"""

import argparse
import json
import os
import platform
import subprocess
import sys
import urllib.request
from datetime import datetime


# ---------------------------------------------------------------------------
# Tool definitions
# ---------------------------------------------------------------------------
# Each tool is described by a compact tuple: (name, description, params).
# Each param is: (name, type, required, default, description).
# These get expanded into the JSON schema format that the OpenAI API expects.

TOOLS = [
    ("read", "Read the contents of a file.", [
        ("file_path", "str", True, None, "Absolute path to the file."),
        ("offset", "int", False, 1, "Line number to start from (1-indexed)."),
        ("limit", "int", False, 2000, "Max lines to read."),
    ]),
    ("write", "Write content to a file (overwrites existing). Creates parent dirs if needed.", [
        ("file_path", "str", True, None, "Absolute path to the file."),
        ("content", "str", True, None, "Full file content."),
    ]),
    ("bash", "Run a bash command. Use this for everything else: searching, editing, tests, etc.", [
        ("command", "str", True, None, "The shell command to run."),
        ("workdir", "str", False, "", "Working directory (default: cwd)."),
        ("timeout", "int", False, 120000, "Timeout in milliseconds."),
    ]),
    ("task_done", "Call this when the task is complete.", [
        ("summary", "str", True, None, "Summary of what was done."),
    ]),
]

TYPE_MAP = {"str": "string", "int": "integer"}


def build_tool_definitions():
    """Convert the compact TOOLS spec into the JSON schema format the API expects."""
    defs = []
    for name, desc, params in TOOLS:
        props = {}
        required = []
        for pname, ptype, preq, pdefault, pdesc in params:
            prop = {"type": TYPE_MAP[ptype], "description": pdesc}
            if pdefault is not None:
                prop["default"] = pdefault
            props[pname] = prop
            if preq:
                required.append(pname)
        defs.append({
            "type": "function",
            "function": {
                "name": name,
                "description": desc,
                "parameters": {"type": "object", "properties": props, "required": required},
            },
        })
    return defs


# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = f"""\
You are a minimal coding agent. Your goal is to complete the user's programming task.

You have access to 4 tools: read, write, bash, and task_done.
Use bash for searching code (grep, find), editing files (sed, etc.), and all other shell operations.

Guidelines:
- Explore the codebase before making changes.
- Follow existing code conventions (style, imports, patterns).
- Run relevant tests or type-checking when appropriate.
- When task is complete, call task_done.
- Be concise and direct.

Platform: {platform.system()} {platform.release()}
CWD: {os.getcwd()}
Date: {datetime.now().strftime("%Y-%m-%d")}"""


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------
# Each tool function returns a string — this gets sent back to the LLM as the
# tool result.  The special sentinel "__TASK_DONE__:<summary>" signals the
# agent loop to stop.

def tool_read(file_path, offset=1, limit=2000):
    """Read a file and return its contents with line numbers."""
    with open(file_path) as f:
        lines = f.readlines()
    start = offset - 1
    selected = lines[start:start + limit]
    total = len(lines)
    content = "".join(f"{i}: {line}" for i, line in enumerate(selected, start=offset))
    if not content.endswith("\n"):
        content += "\n"
    return f"Path: {file_path}\nLines: {offset}-{min(offset + limit - 1, total)} of {total}\n\n{content}"


def tool_write(file_path, content):
    """Write content to a file, creating parent directories if needed."""
    os.makedirs(os.path.dirname(os.path.abspath(file_path)), exist_ok=True)
    with open(file_path, "w") as f:
        f.write(content)
    return f"Wrote {len(content)} bytes to {file_path}"


def tool_bash(command, workdir="", timeout=120000):
    """Run a shell command and return combined stdout/stderr."""
    cwd = workdir or None
    try:
        r = subprocess.run(
            command, shell=True, capture_output=True, text=True,
            cwd=cwd, timeout=timeout / 1000,
        )
    except subprocess.TimeoutExpired:
        return "(timeout)"
    except Exception as e:
        return f"Error: {e}"
    # Combine stdout and stderr, separated by a newline if both are present.
    parts = [r.stdout, r.stderr] if r.stdout and r.stderr else [r.stdout or r.stderr]
    output = "\n".join(parts)
    if r.returncode != 0:
        output += f"\n(exit code {r.returncode})"
    return output or "(no output)"


# Dispatch table: tool name → implementation function.
# task_done uses a sentinel return value instead of a function.
DISPATCH = {
    "read": tool_read,
    "write": tool_write,
    "bash": tool_bash,
    "task_done": lambda summary: f"__TASK_DONE__:{summary}",
}


def run_tool(name, args):
    """Look up the tool by name and call it with the given kwargs."""
    fn = DISPATCH.get(name)
    return fn(**args) if fn else f"Error: unknown tool '{name}'"


# ---------------------------------------------------------------------------
# API client
# ---------------------------------------------------------------------------
# We use urllib (stdlib) instead of requests to avoid external dependencies.

def log_verbose(header, data):
    """Pretty-print request/response JSON to stderr when --verbose is on."""
    sep = "=" * 60
    print(f"\n{sep}\n{header}\n{sep}\n{json.dumps(data, indent=2)}\n{sep}\n", file=sys.stderr)


def api_request(url, api_key, data=None, verbose=False):
    """
    Send a GET or POST to an OpenAI-compatible endpoint.
    If data is provided, sends a POST with a JSON body; otherwise sends a GET.
    Returns parsed JSON response, or exits on HTTP error.
    """
    method = "POST" if data else "GET"
    body = json.dumps(data).encode() if data else None
    req = urllib.request.Request(url, data=body, method=method)
    req.add_header("Content-Type", "application/json")
    req.add_header("User-Agent", "basic-coding-agent/1.0")
    req.add_header("Authorization", f"Bearer {api_key}")

    if verbose and data:
        log_verbose(f"REQUEST {method} {url}", data)

    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            result = json.loads(resp.read())
    except urllib.error.HTTPError as e:
        print(f"API error {e.code}: {e.read().decode(errors='replace')}", file=sys.stderr)
        sys.exit(1)

    if verbose:
        log_verbose(f"RESPONSE {method} {url}", result)
    return result


# ---------------------------------------------------------------------------
# Main agent loop
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Minimal coding agent")
    parser.add_argument("task", nargs="?", help="Task description. Reads from stdin if omitted.")
    parser.add_argument("--model", default="gpt-4o", help="Model name (default: gpt-4o)")
    parser.add_argument("--base-url", default="https://api.openai.com/v1",
                        help="OpenAI-compatible base URL (default: https://api.openai.com/v1)")
    parser.add_argument("--api-key", default="", help="API key (or set OPENAI_API_KEY env)")
    parser.add_argument("--max-turns", type=int, default=50, help="Max tool-call loop iterations")
    parser.add_argument("--list-models", action="store_true", help="List available models and exit")
    parser.add_argument("--verbose", action="store_true", help="Dump API requests/responses to stderr")
    args = parser.parse_args()

    # Resolve API key from --api-key flag or OPENAI_API_KEY env var.
    api_key = (args.api_key or os.environ.get("OPENAI_API_KEY") or "").strip()
    if not api_key:
        print("Error: OPENAI_API_KEY not set. Provide via --api-key or OPENAI_API_KEY env var.")
        sys.exit(1)

    base_url = args.base_url.rstrip("/")

    # --list-models: fetch GET /models and print them, then exit.
    if args.list_models:
        data = api_request(f"{base_url}/models", api_key, verbose=args.verbose)
        for m in sorted(data.get("data", []), key=lambda m: m.get("id", "")):
            print(m["id"])
        return

    # Read task from CLI arg or stdin.
    if args.task:
        task = args.task
    else:
        task = sys.stdin.read()
    if not task.strip():
        print("No task provided.")
        sys.exit(1)

    # Initialize the conversation with a system prompt and the user's task.
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": task},
    ]
    tool_defs = build_tool_definitions()

    # The core agent loop:
    #   1. Send messages + tool definitions to the LLM.
    #   2. If it responds with tool calls, execute them.
    #   3. Append the assistant message and tool results to the conversation.
    #   4. Repeat until the LLM gives a plain text response or calls task_done.
    for turn in range(args.max_turns):
        resp = api_request(
            f"{base_url}/chat/completions", api_key,
            data={"model": args.model, "messages": messages, "tools": tool_defs, "tool_choice": "auto"},
            verbose=args.verbose,
        )
        msg = resp["choices"][0]["message"]

        # If no tool calls, the LLM is done — print its final answer.
        if not msg.get("tool_calls"):
            print(f"\n{args.model}: {msg.get('content', '')}")
            break

        # Add the assistant's message (including its tool calls) to conversation.
        messages.append({"role": "assistant", **msg})

        # Execute each tool call the LLM requested.
        for tc in msg["tool_calls"]:
            name = tc["function"]["name"]
            try:
                fn_args = json.loads(tc["function"]["arguments"]) if tc["function"]["arguments"] else {}
            except json.JSONDecodeError as e:
                result = f"Error parsing arguments: {e}"
            else:
                print(f"\n{turn + 1}. {name}({json.dumps(fn_args)[:200]})")
                result = run_tool(name, fn_args)

            # Check for the task_done sentinel.
            if isinstance(result, str) and result.startswith("__TASK_DONE__:"):
                print(f"\nTask complete: {result[len('__TASK_DONE__:'):]}")
                return

            # Append the tool result back to the conversation for the next turn.
            messages.append({"role": "tool", "tool_call_id": tc["id"], "content": str(result)})

    else:
        # Loop completed without break — we hit the turn limit.
        print(f"\nReached max turns ({args.max_turns}).")


if __name__ == "__main__":
    main()
