from __future__ import annotations

import argparse
import json
from pathlib import Path

try:
    from tools.human_quality_review import (
        build_pilot_review_pack,
        build_review_template,
        import_review_document,
        render_review_pack_markdown,
    )
except ModuleNotFoundError:
    from human_quality_review import (
        build_pilot_review_pack,
        build_review_template,
        import_review_document,
        render_review_pack_markdown,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Offline blind human quality review workflow.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    export = subparsers.add_parser("export-markdown")
    export.add_argument("review_pack", type=Path)
    export.add_argument("output", type=Path)
    validate = subparsers.add_parser("validate")
    validate.add_argument("reviews", type=Path)
    pilot = subparsers.add_parser("prepare-pilot")
    pilot.add_argument("review_pack", type=Path)
    pilot.add_argument("pilot_pack_output", type=Path)
    pilot.add_argument("markdown_output", type=Path)
    pilot.add_argument("review_template_output", type=Path)
    pilot.add_argument("--blind-id", action="append", required=True)
    pilot.add_argument("--reviewer-id", default="reviewer_01")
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
    if args.command == "prepare-pilot":
        source = json.loads(args.review_pack.read_text(encoding="utf-8"))
        pilot = build_pilot_review_pack(source, args.blind_id)
        template = build_review_template(pilot, reviewer_id=args.reviewer_id)
        for path in (args.pilot_pack_output, args.markdown_output, args.review_template_output):
            path.parent.mkdir(parents=True, exist_ok=True)
        args.pilot_pack_output.write_text(
            json.dumps(pilot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        args.markdown_output.write_text(render_review_pack_markdown(pilot), encoding="utf-8")
        args.review_template_output.write_text(
            json.dumps(template, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(json.dumps({
            "candidate_count": pilot["candidate_count"],
            "blind_review_ids": [item["blind_review_id"] for item in pilot["items"]],
            "human_review_performed": False,
        }))
        return 0
    reviews = import_review_document(args.reviews)
    print(json.dumps({"human_quality_review_schema_version": "1.0", "review_count": len(reviews)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
