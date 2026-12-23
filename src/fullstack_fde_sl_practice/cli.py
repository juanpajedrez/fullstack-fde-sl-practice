"""Command line: process drafts, serve the API, issue a token."""

import argparse
import json
import logging
import sys
from pathlib import Path

import uvicorn

from .api import create_app
from .auth import AuthError, issue_token
from .bootstrap import build_processor
from .config import ROOT, Settings
from .reference_data import ReferenceData


def process(settings: Settings, drafts_path: Path, output_path: Path) -> int:
    drafts = json.loads(drafts_path.read_text(encoding="utf-8"))["drafts"]
    batch = build_processor(settings).process_batch(drafts)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = output_path.with_suffix(".tmp")
    results = [r.model_dump(mode="json") for r in batch.results]
    temporary.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    temporary.replace(output_path)  # readers never see a half-written file

    print(f"{len(batch.results)} drafts routed, results in {output_path}")
    for draft_id, problem in batch.invalid:
        print(f"refused {draft_id}: {problem}", file=sys.stderr)
    return 1 if batch.invalid else 0


def token(settings: Settings, user_id: str) -> int:
    if user_id not in ReferenceData.load(settings.reporting_db).approvers:
        raise AuthError(f"{user_id} is not in approvers.csv")
    print(issue_token(settings.auth_secret, user_id))
    return 0


def serve(settings: Settings, port: int) -> int:
    uvicorn.run(create_app(settings), host="127.0.0.1", port=port)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Ridgeline quote approvals")
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("process", help="route drafts and write the results file")
    p.add_argument("--drafts", type=Path, default=ROOT / "data" / "draft_quotes.json")
    p.add_argument("--output", type=Path, default=ROOT / "outputs" / "routing_results.json")
    s = commands.add_parser("serve", help="start the API")
    s.add_argument("--port", type=int, default=8000)
    t = commands.add_parser("token", help="issue an access token (stands in for SSO)")
    t.add_argument("user_id", help="an ID from approvers.csv, such as S01 or U04")
    args = parser.parse_args()

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    settings = Settings.from_env()
    try:
        if args.command == "process":
            return process(settings, args.drafts, args.output)
        if args.command == "token":
            return token(settings, args.user_id)
        return serve(settings, args.port)
    except AuthError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
