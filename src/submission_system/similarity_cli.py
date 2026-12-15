import argparse
import json
import sys
from pathlib import Path
from submission_system.features import feature_stream
from submission_system.comparison import top_k


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="ЛР2: сходство, требующее ручного разбора")
    parser.add_argument("submissions")
    parser.add_argument("--config", default="data/lab2/config.json")
    parser.add_argument("--query", required=True)
    parser.add_argument("--method", choices=["token", "ast"], default="token")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--threshold", type=float, default=0.5)
    args = parser.parse_args()
    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    index = list(feature_stream(args.submissions, config["allowed_templates"]))
    query = next((f for f in index if f.submission.submission_id == args.query), None)
    if query is None:
        parser.error("Unknown query submission")
    print(json.dumps(top_k(query, index, args.top_k, args.method, args.threshold), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
