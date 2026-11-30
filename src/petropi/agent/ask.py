"""Ask the agent from the command line.

  python -m petropi.agent.ask "k = 6 md, h = 65 ft, ... What is the productivity index?"
  python -m petropi.agent.ask          # a conversation: one message per line, an empty line ends it

Options: --model, --declare (apply the declared default assumptions and list them instead of asking
back), --json (the whole checked answer with the tool trace), --max-steps.
Every message calls a paid API. The key is read from ANTHROPIC_API_KEY (environment, or .env in the
current directory); it is never written anywhere.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from petropi.agent.graph import ask, build_agent

DEFAULT_MODEL = "claude-haiku-5-5"


def load_env(path: Path | None = None) -> None:
    env = path or Path.cwd() / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8-sig").splitlines():  # a byte-order mark is skipped
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip('"'))


def make_model(name: str, max_tokens: int = 2048) -> Any:
    from langchain_anthropic import ChatAnthropic  # imported here: tests run without the package

    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise SystemExit("ANTHROPIC_API_KEY is not set (put it in .env or the environment, never in code)")
    return ChatAnthropic(model=name, max_tokens=max_tokens)


def main(argv: list[str] | None = None, model: Any = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m petropi.agent.ask", description=__doc__.split("\n")[0])
    parser.add_argument("question", nargs="?", help="one question; leave out for a conversation")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--declare", action="store_true",
                        help="apply the declared default assumptions and list them, instead of asking back")
    parser.add_argument("--json", action="store_true", help="print the whole checked answer")
    parser.add_argument("--max-steps", type=int, default=8)
    args = parser.parse_args(argv)
    if model is None:
        load_env()
        model = make_model(args.model)

    def show(answer: dict[str, Any]) -> None:
        print(json.dumps(answer, ensure_ascii=False, indent=2) if args.json else answer["text"])

    policy = "declare" if args.declare else "ask"
    if args.question:
        show(ask(build_agent(model, policy=policy, max_steps=args.max_steps), args.question))
        return 0
    from langgraph.checkpoint.memory import InMemorySaver

    agent = build_agent(model, policy=policy, max_steps=args.max_steps, checkpointer=InMemorySaver())
    for line in sys.stdin:
        if not line.strip():
            break
        show(ask(agent, line.strip(), thread_id="cli"))
        print(flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
