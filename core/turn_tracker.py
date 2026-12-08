"""Model-turn sequence tracker for clean interruption and local stop/mute.

Tracks per-connection turn sequence numbers so cancelled audio turns stop
forwarding immediately without dropping future turns.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict

PENDING_WINDOW_MS = 15000
POST_CANCEL_GRACE_MS = 800


@dataclass
class TurnOutputDecision:
    send_turn_start: bool
    seq: int
    forward_audio: bool


class TurnTracker:
    """Per-connection model turn sequence tracker."""

    def __init__(self) -> None:
        self.turn_seq: int = 1
        self.cancelled_seq: int = 0
        self._output_seen: bool = False
        self._start_sent: bool = False
        self._awaiting_since: float | None = None
        self._pending_cancel: bool = False
        self._cancel_at: float = 0.0
        self._cancelled_before_pending: int = 0

    def on_user_input(self, now_ms: float) -> None:
        in_grace = (now_ms - self._cancel_at) <= POST_CANCEL_GRACE_MS
        if self._pending_cancel and not self._output_seen and not in_grace:
            self.cancelled_seq = self._cancelled_before_pending
            self._pending_cancel = False
        if not in_grace or not self._pending_cancel:
            self._awaiting_since = now_ms

    def on_model_output(self) -> TurnOutputDecision:
        self._output_seen = True
        self._awaiting_since = None
        self._pending_cancel = False
        send_turn_start = not self._start_sent
        self._start_sent = True
        return TurnOutputDecision(
            send_turn_start=send_turn_start,
            seq=self.turn_seq,
            forward_audio=self.turn_seq > self.cancelled_seq,
        )

    def on_boundary(self) -> Dict[str, int]:
        ended = self.turn_seq
        self.turn_seq += 1
        self._output_seen = False
        self._start_sent = False
        self._awaiting_since = None
        self._pending_cancel = False
        return {"ended": ended, "next": self.turn_seq}

    def cancel(self, now_ms: float) -> Dict[str, object]:
        if self.turn_seq <= self.cancelled_seq:
            return {"effect": "already_cancelled", "seq": self.cancelled_seq}
        if self._output_seen:
            self.cancelled_seq = self.turn_seq
            return {"effect": "cancelled_active", "seq": self.turn_seq}
        if self._awaiting_since is not None and (now_ms - self._awaiting_since) <= PENDING_WINDOW_MS:
            self._cancelled_before_pending = self.cancelled_seq
            self.cancelled_seq = self.turn_seq
            self._pending_cancel = True
            self._cancel_at = now_ms
            self._awaiting_since = None
            return {"effect": "cancelled_pending", "seq": self.turn_seq}
        return {"effect": "nothing_pending", "seq": 0}
