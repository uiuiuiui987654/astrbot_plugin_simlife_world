"""Keep the current assistant history entry aligned with a corrected reply."""

from __future__ import annotations

from copy import copy
from typing import Any


def sync_reply(run_context: Any, original: str, corrected: str) -> bool:
    """Replace only a matching final assistant draft, preserving non-text parts.

    AstrBot 4.29.3 appends the draft to run_context.messages before invoking the
    response hooks. Editing LLMResponse alone therefore does not update history.
    A content match prevents touching a different message or another tool turn.
    """
    messages = getattr(run_context, "messages", None)
    if not isinstance(messages, list) or not messages or not original.strip() or original == corrected:
        return False
    message = messages[-1]
    if isinstance(message, dict):
        role, content, tool_calls = message.get("role"), message.get("content"), message.get("tool_calls")
    else:
        role = getattr(message, "role", None)
        content = getattr(message, "content", None)
        tool_calls = getattr(message, "tool_calls", None)
    if role != "assistant" or tool_calls:
        return False
    if isinstance(content, str):
        if content.strip() != original.strip():
            return False
        updated = corrected
    elif isinstance(content, list):
        text_indices = [index for index, part in enumerate(content)
                        if (part.get("type") if isinstance(part, dict) else getattr(part, "type", None)) == "text"]
        text = "".join(content[index].get("text", "") if isinstance(content[index], dict)
                       else getattr(content[index], "text", "") for index in text_indices)
        if not text_indices or text.strip() != original.strip():
            return False
        first = text_indices[0]
        replacement = copy(content[first])
        if isinstance(replacement, dict):
            replacement["text"] = corrected
        else:
            replacement.text = corrected
        updated = [replacement if index == first else part for index, part in enumerate(content)
                   if index == first or index not in text_indices]
    else:
        return False
    if isinstance(message, dict):
        message["content"] = updated
    else:
        message.content = updated
    return True
