"""Compare current prompts with a loose baseline. Never prints the API key.

From the repository root:

    .\\.venv\\Scripts\\python.exe backend/scripts/run_eval.py

Results are written to backend/evals/results.
"""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import Settings  # noqa: E402
from app.services.answers import AnswerGenerator  # noqa: E402
from evals.retrieval_eval import render as render_retrieval  # noqa: E402
from evals.retrieval_eval import run_retrieval_eval  # noqa: E402
from evals.runner import render, run_eval, write_report  # noqa: E402


def parse_args():
    parser = argparse.ArgumentParser(description="Run the fixed KnowOps answer and ticket eval.")
    parser.add_argument(
        "--limit", type=int, default=None, help="Run only the first N cases of each suite."
    )
    parser.add_argument("--suite", choices=("all", "qa", "ticket", "retrieval"), default="all")
    return parser.parse_args()


async def main():
    args = parse_args()
    if args.suite == "retrieval":
        try:
            report, path = run_retrieval_eval()
        except FileNotFoundError:
            print("Prepare the local embedding model before comparing retrieval.")
            return 2
        print(render_retrieval(report))
        print(f"\nWrote {path}")
        return 0
    settings = Settings()
    generator = AnswerGenerator(settings)
    if not generator.configured:
        print("ANSWER_API_KEY or the local answer model is not configured. No request was sent.")
        return 2
    report = await run_eval(generator, limit=args.limit, suite=args.suite)
    report["provider"] = settings.answer_provider
    report["model"] = settings.answer_model
    path = write_report(report)
    print(render(report))
    print(f"\nWrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
