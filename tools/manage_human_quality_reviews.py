from __future__ import annotations

import argparse
import json
from pathlib import Path

try:
    from tools.human_quality_review import import_review_document, render_review_pack_markdown
except ModuleNotFoundError:
    from human_quality_review import import_review_document, render_review_pack_markdown


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Offline blind human quality review workflow.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    export = subparsers.add_parser("export-markdown")
    export.add_argument("review_pack", type=Path)
    export.add_argument("output", type=Path)
    validate = subparsers.add_parser("validate")
    validate.add_argument("reviews", type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "export-markdown":
        pack = json.loads(args.review_pack.read_text(encoding="utf-8"))
        if pack.get("blind_review_pack_schema_version") != "1.0":
            raise SystemExit("Unsupported blind review pack schema version.")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(render_review_pack_markdown(pack), encoding="utf-8")
        print(json.dumps({"candidate_count": pack.get("candidate_count"), "output": str(args.output)}))
        return 0
    reviews = import_review_document(args.reviews)
    print(json.dumps({"human_quality_review_schema_version": "1.0", "review_count": len(reviews)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
