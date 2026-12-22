"""Exit codes, ShkError and Outcome: the result contract of every command (frozen 0.4.0).

0 ok; 1 local error; 2 usage; 3 refused by policy, by a guard before dispatch or by sbatch
--test-only; 4 Sherlock unreachable without a new login; 5 outcome unknown after a dispatched
mutation, a failed sbatch or scancel included (shk status >= 60 s later); 6 status ok but the
newest job of a requested name has an anomaly. A ShkError prints {"ok": false, "error": token,
"message", "hint"}. An Outcome prints its payload as JSON ("ok" defaults to code in (0, 6)), or
the text of Outcome.text() verbatim. nonempty and Once make an empty directory argument and
a repeated target option usage errors.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

EXIT_OK = 0
EXIT_LOCAL = 1
EXIT_USAGE = 2
EXIT_REFUSED = 3
EXIT_UNREACHABLE = 4
EXIT_UNKNOWN = 5
EXIT_ANOMALY = 6


class ShkError(Exception):
    """A failed command: exit code 1-6, a snake_case token, a message and an optional hint."""

    def __init__(self, code: int, token: str, message: str, hint: str | None = None) -> None:
        """Keep the parts of the error payload; the message is also the exception text."""
        super().__init__(message)
        self.code = code
        self.token = token
        self.message = message
        self.hint = hint

    def payload(self) -> dict[str, Any]:
        """The JSON error document."""
        return {"ok": False, "error": self.token, "message": self.message, "hint": self.hint}


@dataclass(frozen=True)
class Outcome:
    """A command result: a JSON payload (or {"text": ...}) and its exit code."""

    payload: dict[str, Any]
    code: int = EXIT_OK

    @classmethod
    def text(cls, text: str, code: int = EXIT_OK) -> Outcome:
        """A result printed verbatim instead of as JSON."""
        return cls({"text": text}, code)


def nonempty(text: str) -> str:
    """A path argument as given; an empty one, which would mean the current directory, is refused."""
    if not text:
        raise argparse.ArgumentTypeError("must not be empty (an unset shell variable?)")
    return text


class Once(argparse.Action):
    """An option given at most once: argparse keeps the last value of a repetition silently."""

    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: str | Sequence[Any] | None,
        option_string: str | None = None,
    ) -> None:
        """Set the value; a second one is a usage error."""
        if getattr(namespace, self.dest) is not self.default:
            parser.error(f"argument {option_string}: given more than once; a command takes one")
        setattr(namespace, self.dest, values)
