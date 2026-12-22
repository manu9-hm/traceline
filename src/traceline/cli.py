"""Command line: generate | run | trace | rejects"""

import argparse
import logging
import sys
import time
from datetime import date
from pathlib import Path

from traceline.db import connect
from traceline.generate import generate
from traceline.pipeline import PipelineError, run
from traceline.trace import trace_lot


def main() -> int:
    parser = argparse.ArgumentParser(prog="traceline", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    p = commands.add_parser("generate", help="create simulated plant files")
    p.add_argument("--folder", type=Path, default=Path("data"))
    p.add_argument("--start", type=date.fromisoformat, default=date(2026, 10, 1))
    p.add_argument("--days", type=int, default=60)
    p.add_argument("--units-per-line", type=int, default=140)

    p = commands.add_parser("run", help="ingest files, build and test the models, write the report")
    p.add_argument("--folder", type=Path, default=Path("data"))
    p.add_argument("--report", type=Path, default=Path("out/report.html"))

    p = commands.add_parser("trace", help="list every device built with a component lot")
    p.add_argument("lot")
    p.add_argument("--out", type=Path, help="also write the device list to this CSV")

    commands.add_parser("rejects", help="count rejected rows by file type and reason")

    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if args.command == "generate":
        key = generate(args.folder, args.start, args.days, args.units_per_line)
        print(f"wrote {sum(key['rows'].values()):,} rows for {args.days} days to {args.folder}/")
        return 0

    with connect() as conn:
        if args.command == "run":
            begun = time.perf_counter()
            try:
                result = run(conn, args.folder, args.report)
            except PipelineError as error:
                print(error, file=sys.stderr)
                return 1
            print(f"finished in {time.perf_counter() - begun:.1f}s, report: {args.report}")
            return 1 if result.failed else 0

        if args.command == "trace":
            found = trace_lot(conn, args.lot, args.out)
            if not found["devices"] and not found["unconfirmed"]:
                print(f"no device contains lot {args.lot}", file=sys.stderr)
                return 1
            print(f"{found['devices']} devices contain {found['lot']}, "
                  f"built {found['first_built']} to {found['last_built']}")
            for status, count in sorted(found["by_status"].items()):
                print(f"  {status:<11}{count:>6}")
            if found["unconfirmed"]:
                print(f"{len(found['unconfirmed'])} more may contain it (their part record was "
                      f"rejected), check by hand:\n  {', '.join(found['unconfirmed'])}")
            return 0

        for row in conn.execute(
            "select dataset, unnest(reasons) as reason, count(*) from ops.rejected_rows "
            "group by 1, 2 order by 1, 3 desc"
        ):
            print(f"{row[0]:<18}{row[1]:<26}{row[2]:>7}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
