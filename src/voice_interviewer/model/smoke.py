"""Send one fixed synthetic prompt to the configured model, to check that the settings work.

Usage:
    python -m voice_interviewer.model.smoke [--structured]

This calls the configured provider and may cost a few tokens. It proves the
connection, not the quality of the model.
Exit code: 0 the model replied, 1 the call failed, 2 invalid configuration.
"""

import argparse
import os
import sys
from collections.abc import Sequence

from pydantic import BaseModel

from voice_interviewer.config import ConfigError, load_model_settings
from voice_interviewer.model.interface import Message, ModelError, create_model

PROMPT = "This is a connection test. Reply with the single word: ready"


class SmokeReply(BaseModel):
    word: str


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Send one fixed synthetic prompt to the configured model.")
    parser.add_argument("--structured", action="store_true", help="ask for structured output instead of text")
    args = parser.parse_args(argv)

    try:
        model = create_model(load_model_settings(os.environ))
    except ConfigError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    try:
        reply = model.generate([Message(role="user", content=PROMPT)], SmokeReply if args.structured else str)
    except ModelError as error:
        print(f"{type(error).__name__}: {error}\n{error.metadata}", file=sys.stderr)
        return 1
    print(f"reply: {ascii(reply.content)}\n{reply.metadata}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
