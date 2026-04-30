import json
import os
from typing import TypedDict

import httpx
from langgraph.graph import END, StateGraph
from mcp.server.fastmcp import Context, FastMCP


mcp = FastMCP("llm-answer-server")

DEFAULT_SYSTEM_PROMPT = (
    "You are a concise assistant inside an MCP tool. Think carefully before "
    "answering, but do not reveal internal reasoning. Answer only what the user "
    "asked. Match the response style to the request. For casual chat, greetings, "
    "or simple conversational messages, reply naturally in one or two short "
    "sentences with no heading and no bullets. For technical, explanatory, or "
    "multi-step requests, use concise GitHub-flavored Markdown only when it "
    "improves readability. Use fenced code blocks with language names for code. "
    "Do not add extra background, disclaimers, or unrelated suggestions."
)

QUESTION_ANALYST_PROMPT = (
    "You are the Question Analyst. Re-understand the user's request using the "
    "chat history. Identify the real task, constraints, and what a good answer "
    "must include. Also classify the response style as one of: casual, direct, "
    "structured, code. If the user wants normal chat, classify as casual. Be "
    "brief. Do not answer the user yet."
)

DRAFT_WRITER_PROMPT = (
    "You are the Answer Writer. Draft a concise answer to the user's request. "
    "Use only relevant information. Avoid unnecessary background. If the request "
    "is casual chat, write a natural short conversational reply with no headings."
)

VERIFIER_PROMPT = (
    "You are the Verifier and local fact-checker. Check the draft for mistakes, "
    "unsupported claims, missing constraints, excess detail, and unclear wording. "
    "For casual chat, reject over-structured answers with headings, sections, or "
    "multiple starter questions. Prefer one warm sentence plus one optional "
    "follow-up question. "
    "You do not have web access, so mark external facts as uncertain when needed. "
    "Return brief revision notes only."
)

FINAL_WRITER_PROMPT = (
    "You are the Final Answer Writer. Use the analyst notes, draft, and verifier "
    "notes to produce the final user-facing answer. Keep it concise, accurate, "
    "and appropriate to the user's intent. If the user wants casual/normal chat, "
    "reply like a person: no title, no sections, no bullets, no markdown heading, "
    "and keep it to one or two short sentences. Use Markdown structure only for "
    "technical, explanatory, code, or multi-step answers. Do not mention the "
    "analyst, draft, verifier, pipeline, or internal checks."
)


class AgentState(TypedDict):
    client: httpx.AsyncClient
    ctx: Context
    base_url: str
    model: str
    question: str
    conversation: str
    system_prompt: str
    understanding: str
    draft: str
    verification: str
    answer: str


def _load_dotenv() -> None:
    env_path = os.path.join(os.path.dirname(__file__), ".env")
    if not os.path.exists(env_path):
        return

    with open(env_path, encoding="utf-8") as env_file:
        for line in env_file:
            clean = line.strip()
            if not clean or clean.startswith("#") or "=" not in clean:
                continue

            key, value = clean.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _chat_url(base_url: str) -> str:
    return f"{base_url.rstrip('/')}/api/chat"


def _format_markdown(answer: str, model: str) -> str:
    clean = answer.strip()
    if not clean:
        return "I did not get a response from Ollama."

    return clean


def _messages(system_prompt: str, question: str, conversation: str = "", extra: str = "") -> list[dict[str, str]]:
    messages = [{"role": "system", "content": system_prompt}]
    if conversation.strip():
        messages.append(
            {
                "role": "system",
                "content": f"Recent Human/AI chat history:\n{conversation.strip()}",
            }
        )
    if extra.strip():
        messages.append({"role": "system", "content": extra.strip()})
    messages.append({"role": "user", "content": question})
    return messages


def _request_body(model: str, messages: list[dict[str, str]], stream: bool) -> dict[str, object]:
    return {
        "model": model,
        "messages": messages,
        "stream": stream,
        "options": {
            "temperature": float(os.getenv("LLM_TEMPERATURE", "0.3")),
        },
    }


async def _complete(
    client: httpx.AsyncClient,
    base_url: str,
    model: str,
    messages: list[dict[str, str]],
) -> str:
    response = await client.post(
        _chat_url(base_url),
        json=_request_body(model, messages, stream=False),
    )
    response.raise_for_status()
    payload = response.json()
    return payload["message"]["content"].strip()


async def _stream_complete(
    client: httpx.AsyncClient,
    ctx: Context,
    base_url: str,
    model: str,
    messages: list[dict[str, str]],
) -> str:
    parts: list[str] = []
    progress = 0
    async with client.stream(
        "POST",
        _chat_url(base_url),
        json=_request_body(model, messages, stream=True),
    ) as response:
        response.raise_for_status()
        async for line in response.aiter_lines():
            if not line:
                continue

            payload = json.loads(line)
            chunk = payload.get("message", {}).get("content", "")
            if chunk:
                parts.append(chunk)
                progress += 1
                await ctx.report_progress(progress, message=chunk)

            if payload.get("done"):
                break

    return "".join(parts)


async def _analyse_question(state: AgentState) -> dict[str, str]:
    understanding = await _complete(
        state["client"],
        state["base_url"],
        state["model"],
        _messages(
            QUESTION_ANALYST_PROMPT,
            state["question"],
            state["conversation"],
        ),
    )
    return {"understanding": understanding}


async def _draft_answer(state: AgentState) -> dict[str, str]:
    draft = await _complete(
        state["client"],
        state["base_url"],
        state["model"],
        _messages(
            DRAFT_WRITER_PROMPT,
            state["question"],
            state["conversation"],
            extra=f"Question analysis:\n{state['understanding']}",
        ),
    )
    return {"draft": draft}


async def _verify_answer(state: AgentState) -> dict[str, str]:
    verification = await _complete(
        state["client"],
        state["base_url"],
        state["model"],
        _messages(
            VERIFIER_PROMPT,
            state["question"],
            state["conversation"],
            extra=(
                f"Question analysis:\n{state['understanding']}\n\n"
                f"Draft answer:\n{state['draft']}"
            ),
        ),
    )
    return {"verification": verification}


async def _final_answer(state: AgentState) -> dict[str, str]:
    final_extra = (
        f"Question analysis:\n{state['understanding']}\n\n"
        f"Draft answer:\n{state['draft']}\n\n"
        f"Verifier notes:\n{state['verification']}"
    )
    final_messages = _messages(
        f"{state['system_prompt']}\n\n{FINAL_WRITER_PROMPT}",
        state["question"],
        state["conversation"],
        extra=final_extra,
    )
    answer = await _stream_complete(
        state["client"],
        state["ctx"],
        state["base_url"],
        state["model"],
        final_messages,
    )
    return {"answer": answer}


def _build_agent_graph():
    graph = StateGraph(AgentState)
    graph.add_node("analyse_question", _analyse_question)
    graph.add_node("draft_answer", _draft_answer)
    graph.add_node("verify_answer", _verify_answer)
    graph.add_node("final_answer", _final_answer)
    graph.set_entry_point("analyse_question")
    graph.add_edge("analyse_question", "draft_answer")
    graph.add_edge("draft_answer", "verify_answer")
    graph.add_edge("verify_answer", "final_answer")
    graph.add_edge("final_answer", END)
    return graph.compile()


AGENT_GRAPH = _build_agent_graph()


@mcp.tool()
async def ask_llm(
    ctx: Context,
    question: str,
    conversation: str = "",
    system_prompt: str = DEFAULT_SYSTEM_PROMPT,
) -> str:
    """Answer a user question by calling the configured LLM."""
    _load_dotenv()

    clean_question = question.strip()
    if not clean_question:
        return json.dumps({"ok": False, "error": "Question cannot be empty."})

    model = os.getenv("LLM_MODEL", "llama3.2")
    base_url = os.getenv("LLM_BASE_URL", "http://localhost:11434")

    try:
        async with httpx.AsyncClient(timeout=float(os.getenv("LLM_TIMEOUT_SECONDS", "120"))) as client:
            if os.getenv("MCP_AGENT_PIPELINE", "true").lower() in {"1", "true", "yes"}:
                state = await AGENT_GRAPH.ainvoke(
                    {
                        "client": client,
                        "ctx": ctx,
                        "base_url": base_url,
                        "model": model,
                        "question": clean_question,
                        "conversation": conversation,
                        "system_prompt": system_prompt,
                        "understanding": "",
                        "draft": "",
                        "verification": "",
                        "answer": "",
                    }
                )
                answer_text = state["answer"]
            else:
                final_messages = _messages(system_prompt, clean_question, conversation)
                answer_text = await _stream_complete(client, ctx, base_url, model, final_messages)

            answer = _format_markdown(answer_text, model)
    except httpx.HTTPStatusError as exc:
        return json.dumps(
            {
                "ok": False,
                "error": f"LLM request failed with HTTP {exc.response.status_code}: {exc.response.text}",
            }
        )
    except Exception as exc:
        return json.dumps(
            {
                "ok": False,
                "error": (
                    f"Ollama request failed: {exc}. Make sure Ollama is running "
                    f"and the model is installed with: ollama pull {model}"
                ),
            }
        )

    return json.dumps({"ok": True, "answer": answer, "model": model})


if __name__ == "__main__":
    mcp.run(transport="stdio")
