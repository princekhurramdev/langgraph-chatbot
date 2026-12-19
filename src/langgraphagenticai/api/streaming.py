"""Turn LangGraph runs and checkpoints into UI events / history items."""

import json

from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage

from src.langgraphagenticai.nodes.approval_node import DECLINED_MESSAGE
from src.langgraphagenticai.utils import message_text

INTERRUPT_CHANNEL = "__interrupt__"
MAX_SNIPPET = 400


def sse(event, data) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def tool_payload(message: ToolMessage) -> dict:
    """Structure a tool result for the UI: web sources or document passages."""
    content = message_text(message)
    name = message.name or "tool"

    if name == "search_documents":
        passages = []
        for block in content.split("\n\n---\n\n"):
            citation, _, text = block.partition("\n")
            if citation.startswith("["):
                passages.append({"citation": citation, "text": text[:MAX_SNIPPET]})
        return {"kind": "docs", "name": name, "passages": passages, "text": content if not passages else ""}

    try:
        data = json.loads(content)
    except (TypeError, ValueError):
        data = None
    if isinstance(data, dict) and isinstance(data.get("results"), list):
        sources = [
            {
                "title": item.get("title") or item.get("url", ""),
                "url": item.get("url", ""),
                "snippet": (item.get("content") or "")[:MAX_SNIPPET],
            }
            for item in data["results"]
        ]
        return {"kind": "web", "name": name, "query": data.get("query", ""), "sources": sources}

    return {"kind": "other", "name": name, "text": content[:2000]}


def tool_call_items(message: AIMessage) -> list[dict]:
    return [{"role": "tool_call", "name": call["name"], "args": call["args"]} for call in message.tool_calls or []]


def history_from_messages(messages) -> list[dict]:
    """Rebuild the chat transcript the UI shows from the checkpointed messages."""
    items = []
    for message in messages:
        if isinstance(message, HumanMessage):
            items.append({"role": "user", "content": message_text(message)})
        elif isinstance(message, AIMessage):
            text = message_text(message)
            if text:
                items.append({"role": "assistant", "content": text})
            items.extend(tool_call_items(message))
        elif isinstance(message, ToolMessage):
            if message_text(message) == DECLINED_MESSAGE:
                items.append({"role": "event", "content": "Web search declined"})
            else:
                items.append({"role": "tool", **tool_payload(message)})
    return items


def _price_for(model_name, prices):
    """(input, output) USD per 1M tokens for a model; OpenAI may report a dated name like gpt-x-2026-01-01."""
    for name in sorted(prices, key=len, reverse=True):
        if model_name == name or model_name.startswith(f"{name}-"):
            return prices[name]
    return None


def chat_usage(messages, prices=None) -> dict:
    """
    Tokens used by a chat's replies, and their estimated cost in USD when every reply's model
    has a price in app_config.ini (otherwise cost is None). Auto-titles are not included.
    """
    prices = prices or {}
    input_tokens = output_tokens = 0
    cost, priced = 0.0, True
    for message in messages:
        usage = getattr(message, "usage_metadata", None) if isinstance(message, AIMessage) else None
        if not usage:
            continue
        tokens_in, tokens_out = usage.get("input_tokens", 0), usage.get("output_tokens", 0)
        input_tokens += tokens_in
        output_tokens += tokens_out
        price = _price_for((message.response_metadata or {}).get("model_name", ""), prices)
        if price is None:
            priced = False
        else:
            cost += (tokens_in * price[0] + tokens_out * price[1]) / 1_000_000
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
        "cost": round(cost, 6) if priced and prices and input_tokens + output_tokens else None,
    }


def read_thread(checkpointer, thread_id):
    """Return (messages, pending_interrupt_value) straight from the checkpointer."""
    saved = checkpointer.get_tuple({"configurable": {"thread_id": thread_id}})
    if saved is None:
        return [], None
    messages = saved.checkpoint.get("channel_values", {}).get("messages", [])
    pending = None
    for _task_id, channel, value in saved.pending_writes or []:
        if channel == INTERRUPT_CHANNEL:
            interrupts = value if isinstance(value, (list, tuple)) else [value]
            if interrupts:
                pending = getattr(interrupts[0], "value", interrupts[0])
                break
    return messages, pending


def pending_interrupt(graph, config):
    for task in graph.get_state(config).tasks:
        for pending in task.interrupts:
            return pending.value
    return None


def run_events(graph, graph_input, config, nodes=None, save_partial=False):
    """
    Stream a graph run as (event, data) pairs:
    token, tool_call, tool_result, and finally interrupt if the graph paused.

    With save_partial, a run stopped in the middle of a reply (the generator is closed, e.g. the
    user clicked Stop) saves the text written so far to the chat, so it is still there on reload.
    """
    stream = graph.stream(graph_input, config=config, stream_mode=["messages", "updates"])
    partial = []  # tokens of the reply being written right now; not saved until its node finishes
    try:
        for mode, chunk in stream:
            if mode == "messages":
                message, metadata = chunk
                if nodes and metadata.get("langgraph_node") not in nodes:
                    continue
                if isinstance(message, AIMessageChunk):
                    piece = message_text(message)
                    if piece:
                        partial.append(piece)
                        yield "token", {"text": piece}
                continue

            partial = []  # a node finished, so its reply is saved in the checkpoint
            for node, update in chunk.items():
                if not isinstance(update, dict):
                    continue
                for message in update.get("messages", []) or []:
                    if node == "chatbot" and isinstance(message, AIMessage):
                        for item in tool_call_items(message):
                            yield "tool_call", item
                    elif node == "tools" and isinstance(message, ToolMessage):
                        yield "tool_result", {"role": "tool", **tool_payload(message)}
    except GeneratorExit:
        stream.close()
        text = "".join(partial)
        if save_partial and text.strip():
            graph.update_state(config, {"messages": [AIMessage(content=text)]}, as_node="chatbot")
        raise

    pending = pending_interrupt(graph, config)
    if pending is not None:
        yield "interrupt", pending
