# MCP LLM Chat

This Chainlit app is connected to a local MCP backend that calls Ollama for Markdown-formatted answers.

The backend uses a small LangGraph review pipeline to understand the question, draft, verify, and then stream a concise final answer.

Try questions like:

```text
Explain MCP in simple words.
Draft a short email asking for a meeting.
```

The app automatically memorizes chat history during the session. You can inspect or reset it:

```text
history
clear history
```
