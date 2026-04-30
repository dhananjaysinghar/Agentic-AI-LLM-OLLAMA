# Chainlit MCP LLM App

This project contains a Chainlit front end connected to a local MCP backend.
The MCP server calls a local Ollama model and returns a Markdown-formatted answer to Chainlit.

## Files

- `app.py` - Chainlit app and chat command handling.
- `mcp_llm_server.py` - Local MCP server with a LangGraph-orchestrated LLM answering tool.
- `requirements.txt` - Python dependencies.

## Configure Ollama

Install Ollama, start it, and pull a model:

```bash
ollama pull llama3.2
```

The app uses this `.env` by default:

```bash
LLM_MODEL=llama3.2
LLM_BASE_URL=http://localhost:11434
LLM_TIMEOUT_SECONDS=120
LLM_TEMPERATURE=0.2
MCP_AGENT_PIPELINE=true
```

## Run

Double-click `start.command`.

That starts Ollama if needed, pulls the configured model if it is missing, then starts Chainlit. The MCP backend is launched automatically whenever the app needs an LLM answer, and the MCP backend talks to Ollama.

Or run it from Terminal:

```bash
./start.sh
```

Manual setup:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Open the URL Chainlit prints, usually `http://localhost:8000`.

You can still use Chainlit directly if you want live reload:

```bash
chainlit run app.py -w
```

## Try It

```text
Explain MCP in simple words.
Write a Python function to validate an email address.
```

## In-Memory Chat History

The Chainlit app automatically keeps `Human` questions and `AI` answers in memory for the active chat session. Each new question sends recent chat history to the MCP/Ollama tool as context.

```text
history
clear history
```

Chat history memory resets when the chat session/app restarts.

## MCP Tools

The backend exposes these tools:

- `ask_llm(question, conversation, system_prompt)`

The default tool prompt asks Ollama to adapt the response style: casual chat stays short and natural, while technical or multi-step answers use useful Markdown structure.

Responses stream from Ollama through MCP progress notifications into Chainlit, so text appears as the model generates it instead of waiting for the full answer.

The MCP backend runs a lightweight local LangGraph pipeline before the final answer:

- Question Analyst: re-understands the request and constraints.
- Answer Writer: drafts a concise answer.
- Verifier: checks for excess detail, missing constraints, and obvious issues.
- Final Writer: streams the final concise Markdown answer.

Set `MCP_AGENT_PIPELINE=false` in `.env` to skip the internal agent checks and answer directly.
