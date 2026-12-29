"""Project the pinned SDK's native session events into the clinical timeline."""
from __future__ import annotations

import json

from backend.app.harness.dsh_plugins import TOOLS, decision_purpose

LIFECYCLE = {
    "turn/start", "turn/end", "step/start", "step/end", "tool/call", "tool/result",
    "llm/retry-started",
}


def clinical_event(notification, session_id):
    if notification.method != "session.event" or notification.payload.get("sessionId") != session_id:
        return None
    event = notification.payload["event"]
    kind = event["type"]
    if kind not in LIFECYCLE:
        return None
    data = event["data"]
    payload = {
        "type": kind,
        "sdk_sequence": event.get("seq"),
        "turn": data.get("turn"),
        "step": data.get("step"),
    }
    if kind == "tool/call":
        name, call_id = data.get("name"), data.get("callId")
        if name not in TOOLS or not isinstance(call_id, str):
            return None
        arguments = data.get("arguments")
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments)
            except json.JSONDecodeError:
                arguments = None
        payload.update(tool=name, call_id=call_id, purpose=decision_purpose(arguments))
    elif kind == "tool/result":
        message = data["message"]
        payload.update(call_id=message["toolCallId"], ok=not message.get("isError", False))
    elif kind == "turn/end":
        payload["reason"] = data["reason"]["kind"]
    return payload
