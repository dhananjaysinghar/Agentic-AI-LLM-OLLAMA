from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import chainlit as cl
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


APP_DIR = Path(__file__).parent.resolve()
SERVER_PATH = APP_DIR / "mcp_llm_server.py"


HELP_TEXT = (
    "Ask me anything. Your message is sent to the local MCP server, "
    "and the MCP server calls the configured LLM to generate the answer.\n\n"
    "I automatically remember user questions and AI answers during this session. "
    "Use `history` to view it or `clear history` to reset it."
)


def _extract_text(result: Any) -> str:
    content = getattr(result, "content", [])
    if not content:
        return "{}"

    first = content[0]
    return getattr(first, "text", str(first))


async def _call_mcp(
    tool_name: str,
    arguments: dict[str, Any],
    progress_callback: Any | None = None,
) -> dict[str, Any]:
    server_params = StdioServerParameters(
        command=sys.executable,
        args=[str(SERVER_PATH)],
    )

    async with stdio_client(server_params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            result = await session.call_tool(
                tool_name,
                arguments,
                progress_callback=progress_callback,
            )
            return json.loads(_extract_text(result))


def _conversation_text() -> str:
    history: list[dict[str, str]] = cl.user_session.get("chat_history", [])
    if not history:
        return ""

    lines = [f"{item['role']}: {item['content']}" for item in history[-20:]]
    return "Chat history memory from this session:\n" + "\n".join(lines)


def _remember(role: str, content: str) -> None:
    history: list[dict[str, str]] = cl.user_session.get("chat_history", [])
    history.append({"role": role, "content": content})
    cl.user_session.set("chat_history", history[-20:])


async def _handle_history_command(text: str) -> bool:
    lowered = text.strip().lower()

    if lowered in {"history", "chat history", "show history", "memory", "memories"}:
        history = cl.user_session.get("chat_history", [])
        if not history:
            await cl.Message(content="No chat history is memorized yet.").send()
            return True

        lines = []
        for index, item in enumerate(history, start=1):
            lines.append(f"{index}. **{item['role']}**: {item['content']}")
        await cl.Message(content="## Chat History Memory\n\n" + "\n\n".join(lines)).send()
        return True

    if lowered in {"clear history", "clear memory", "clear memories", "reset history"}:
        count = len(cl.user_session.get("chat_history", []))
        cl.user_session.set("chat_history", [])
        await cl.Message(content=f"Cleared {count} chat history item(s).").send()
        return True

    return False


@cl.on_chat_start
async def on_chat_start() -> None:
    cl.user_session.set("chat_history", [])
    await cl.Message(
        content=(
            "Hi, I'm connected to your local MCP LLM backend.\n\n"
            f"{HELP_TEXT}"
        )
    ).send()


@cl.on_message
async def on_message(message: cl.Message) -> None:
    question = message.content.strip()
    if not question:
        await cl.Message(content="Please send a question.").send()
        return

    if await _handle_history_command(question):
        return

    conversation = _conversation_text()
    _remember("Human", question)
    response = cl.Message(content="")
    streamed_parts: list[str] = []
    await response.send()

    async def stream_mcp_progress(
        progress: float,
        total: float | None,
        message: str | None,
    ) -> None:
        if message:
            streamed_parts.append(message)
            await response.stream_token(message)

    try:
        payload = await _call_mcp(
            "ask_llm",
            {
                "question": question,
                "conversation": conversation,
            },
            progress_callback=stream_mcp_progress,
        )
    except Exception as exc:
        await response.stream_token(f"I could not reach the MCP backend: `{exc}`")
        await response.update()
        return

    if not payload.get("ok"):
        if streamed_parts:
            await response.stream_token(
                "\n\n---\n\n"
                f"Streaming stopped: {payload.get('error', 'Something went wrong.')}"
            )
        else:
            await response.stream_token(payload.get("error", "Something went wrong."))
        await response.update()
        return

    answer = payload["answer"]
    _remember("AI", answer)
    if not streamed_parts:
        await response.stream_token(answer)
    await response.update()


def main() -> int:
    args = sys.argv[1:]
    defaults = []
    if "--host" not in args:
        defaults.extend(["--host", "127.0.0.1"])
    if "--port" not in args and "-p" not in args:
        defaults.extend(["--port", "8000"])

    command = [
        sys.executable,
        "-m",
        "chainlit",
        "run",
        str(Path(__file__).resolve()),
        *defaults,
        *args,
    ]
    return subprocess.call(command)


if __name__ == "__main__":
    raise SystemExit(main())
