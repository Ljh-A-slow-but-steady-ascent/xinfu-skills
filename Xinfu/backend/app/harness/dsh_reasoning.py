"""Read native DSH assistant deltas from the per-run Cordis relay."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from threading import Lock

from backend.app.harness.schemas import ReasoningBlock


@dataclass(frozen=True)
class AssistantSnapshot:
    text: str
    reasoning: list[ReasoningBlock]


class AssistantFeed:
    def __init__(self, path: Path):
        self.path = path
        self.lock = Lock()
        self.offset = 0
        self.reasoning: dict[str, ReasoningBlock] = {}
        self.attempt: str | None = None
        self.text: dict[int, str] = {}

    def append_evidence(self, delta: str):
        with self.lock:
            self.text[0] = self.text.get(0, "") + delta

    def snapshot(self, *, settled: bool = False) -> AssistantSnapshot:
        with self.lock:
            try:
                with self.path.open("rb") as source:
                    source.seek(self.offset)
                    for line in source:
                        if not line.endswith(b"\n"):
                            break
                        self.offset += len(line)
                        self._append(json.loads(line))
            except FileNotFoundError:
                pass
            return AssistantSnapshot(
                text="".join(self.text[index] for index in sorted(self.text)),
                reasoning=[
                    block.model_copy(update={"running": block.running and not settled})
                    for block in self.reasoning.values()
                ],
            )

    def _append(self, frame: dict) -> None:
        kind = frame["kind"]
        if kind == "start":
            self.attempt = frame["attempt"]
            self.text.clear()
        elif kind == "discard" and frame["attempt"] == self.attempt:
            self.attempt = None
            self.text.clear()
        elif kind == "text" and frame["attempt"] == self.attempt:
            index = frame["index"]
            self.text[index] = self.text.get(index, "") + frame["text"]
        elif kind == "reasoning":
            key = frame["id"]
            if frame.get("done"):
                if key in self.reasoning:
                    self.reasoning[key].running = False
            else:
                block = self.reasoning.setdefault(key, ReasoningBlock(id=key, text="", running=True))
                block.text += frame["text"]
