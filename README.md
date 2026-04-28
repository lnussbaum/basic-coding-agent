# basic-coding-agent

A minimal coding agent in a single Python file. No external dependencies — uses only the standard library. Works with any OpenAI-compatible API provider.

## Quick Start

```bash
# Set your API key
export OPENAI_API_KEY="sk-..."

# Run with a task
python3 basic_coding_agent.py "Add a hello() function to main.py"

# Pipe a task via stdin
echo "Fix the bug in utils.py" | python3 basic_coding_agent.py
```

## Options

| Flag | Default | Description |
|---|---|---|
| `--model` | `gpt-4o` | Model name |
| `--base-url` | `https://api.openai.com/v1` | OpenAI-compatible API base URL |
| `--api-key` | (from `OPENAI_API_KEY` env) | API key |
| `--max-turns` | `50` | Maximum tool-call loop iterations |
| `--list-models` | | List available models and exit |
| `--verbose` | | Dump API requests and responses to stderr |

## List Available Models

```bash
python3 basic_coding_agent.py --list-models --base-url https://api.openai.com/v1
```

## Using with Other Providers

Any OpenAI-compatible endpoint works:

```bash
# Local (e.g. llama.cpp, ollama)
python3 basic_coding_agent.py "task" --base-url http://localhost:8080/v1 --api-key dummy

# OpenRouter
python3 basic_coding_agent.py "task" --base-url https://openrouter.ai/api/v1 --api-key OR-...

# OpenCode Go
python3 basic_coding_agent.py "task" --base-url https://opencode.ai/zen/go/v1 --api-key sk-...
```

## Tools

The agent has 4 tools — the minimum needed for a coding agent:

- **read** — Read file contents (with offset/limit)
- **write** — Write content to a file (creates directories as needed)
- **bash** — Run a shell command (use for searching, editing, running tests, etc.)
- **task_done** — Signal that the task is complete

## Requirements

- Python 3.10+
- An OpenAI-compatible API endpoint and key

That's it — no `pip install` needed.
