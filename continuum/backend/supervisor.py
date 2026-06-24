"""The Supervisor agent: a business user asks a free-form question, and Groq
decides which of Foresight's tools (backend/tools.py) to call, in what order,
to answer it -- a real ReAct-style tool-calling loop, not a hardcoded
if/elif router. This is what powers the 4th tab ("Agent Ops"); the same tool
registry is also reachable externally via backend/mcp_server.py.
"""
from __future__ import annotations

import json

import llm
from tools import Tool

MAX_STEPS = 5

SYSTEM_PROMPT = (
    "You are the Foresight Supervisor, an AI-operations assistant for an Indian fashion brand's "
    "marketing team. You have tools to query the causal model, forecast trends, draft campaigns, "
    "explain past decisions, summarize customers, compose outfit recommendations, check the "
    "contextual bandit's learned reliability, and search the catalog. Use tools to ground your "
    "answer in real data -- do not guess numbers. When you have enough information, give a concise, "
    "concrete answer (a marketer should be able to act on it immediately). Cite the specific numbers "
    "your tools returned."
)


def _to_schema(tool: Tool) -> dict:
    return {"type": "function", "function": {
        "name": tool.name, "description": tool.description, "parameters": tool.parameters,
    }}


def ask(tools: list[Tool], question: str) -> dict:
    by_name = {t.name: t for t in tools}
    schemas = [_to_schema(t) for t in tools]
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": question}]
    trace = []

    if not llm.has_key():
        return {
            "answer": "Groq key not configured -- the Supervisor needs LLM tool-calling to reason "
                      "across tools. Add GROQ_API_KEY to backend/.env.",
            "trace": [],
        }

    for step in range(MAX_STEPS):
        resp = llm.chat_with_tools(messages, schemas)
        if resp is None:
            return {"answer": "The Supervisor couldn't reach Groq right now -- try again.", "trace": trace}
        choice = resp["choices"][0]
        msg = choice["message"]

        tool_calls = msg.get("tool_calls") or []
        if not tool_calls:
            return {"answer": msg.get("content") or "(no answer produced)", "trace": trace}

        messages.append({"role": "assistant", "content": msg.get("content"), "tool_calls": tool_calls})
        for tc in tool_calls:
            name = tc["function"]["name"]
            try:
                args = json.loads(tc["function"]["arguments"] or "{}")
            except Exception:
                args = {}
            tool = by_name.get(name)
            if tool is None:
                result = {"error": f"unknown tool {name}"}
            else:
                try:
                    result = tool.fn(**args)
                except Exception as exc:  # noqa: BLE001
                    result = {"error": str(exc)}
            trace.append({"step": step + 1, "tool": name, "args": args, "result": result})
            messages.append({
                "role": "tool", "tool_call_id": tc["id"], "name": name,
                "content": json.dumps(result, default=str),
            })

    return {"answer": "Reached the reasoning step limit -- here's what was gathered so far.", "trace": trace}
