"""真实岗位数据同步 CLI（运维/首次导入用）。

用法示例：
    python sync_positions.py gov --pages 30 --replace-generated
    python sync_positions.py gov --keyword Java --pages 2
    python sync_positions.py file positions.csv --source enterprise --replace-generated
    python sync_positions.py api --url https://api.example.com/jobs --key xxx --items-path data.items
    python sync_positions.py runs
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from app.config import load_env  # noqa: E402

load_env()

from app.db import init_db  # noqa: E402
from app.services.job_sources import sync as job_sync  # noqa: E402


def _print(result) -> None:
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))


def main() -> int:
    parser = argparse.ArgumentParser(description="真实岗位数据同步")
    sub = parser.add_subparsers(dest="command", required=True)

    gov = sub.add_parser("gov", help="人社部中国公共招聘网")
    gov.add_argument("--pages", type=int, default=1)
    gov.add_argument("--keyword", default="")
    gov.add_argument("--education", default="")
    gov.add_argument("--area", default="")
    gov.add_argument("--delay", type=float, default=0.5)
    gov.add_argument("--replace-generated", action="store_true")

    file_parser = sub.add_parser("file", help="CSV / JSON / XLSX 文件导入")
    file_parser.add_argument("path")
    file_parser.add_argument("--source", default="dataset", choices=["dataset", "enterprise"])
    file_parser.add_argument("--replace-generated", action="store_true")

    api = sub.add_parser("api", help="第三方招聘 API")
    api.add_argument("--url", required=True)
    api.add_argument("--key", default="")
    api.add_argument("--items-path", default="items")
    api.add_argument("--limit", type=int, default=100)
    api.add_argument("--field-map", default="{}", help='JSON，如 {"title":"jobName"}')
    api.add_argument("--replace-generated", action="store_true")

    runs = sub.add_parser("runs", help="查看最近同步记录")
    runs.add_argument("--limit", type=int, default=10)

    args = parser.parse_args()
    init_db()

    if args.command == "gov":
        _print(
            job_sync.run_gov_sync(
                pages=args.pages,
                keyword=args.keyword,
                education=args.education,
                area=args.area,
                delay=args.delay,
                replace_generated=args.replace_generated,
            )
        )
    elif args.command == "file":
        data = Path(args.path).read_bytes()
        _print(
            job_sync.run_file_sync(
                data,
                Path(args.path).name,
                source=args.source,
                replace_generated=args.replace_generated,
            )
        )
    elif args.command == "api":
        field_map = json.loads(args.field_map or "{}")
        _print(
            job_sync.run_api_sync(
                url=args.url,
                api_key=args.key,
                items_path=args.items_path,
                field_map=field_map,
                limit=args.limit,
                replace_generated=args.replace_generated,
            )
        )
    elif args.command == "runs":
        for item in job_sync.list_runs(args.limit):
            item.pop("detail_json", None)
            _print(item)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
