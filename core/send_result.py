"""What the platform acknowledged, independently of generation success."""

import asyncio
from dataclasses import dataclass


@dataclass(frozen=True)
class SendResult:
    text: str
    complete: bool
    interrupted: bool = False
    history_saved: bool = True

    def __bool__(self) -> bool:
        return bool(self.text)


def finished(result: bool | SendResult) -> bool:
    return bool(result) and (not isinstance(result, SendResult) or (result.complete and result.history_saved))


class SendCancelled(asyncio.CancelledError):
    """Cancellation that carries bubbles already acknowledged by the platform."""

    def __init__(self, result: SendResult):
        super().__init__("proactive delivery cancelled")
        self.result = result
