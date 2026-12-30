"""Generate offline, synthetic authentication records."""
import argparse
import json
import random
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

DEFAULT = Path(__file__).resolve().parents[1] / "data/auth.jsonl"


def generate(count, seed, end):
    rng = random.Random(seed)
    failures = (count * 15 + 50) // 100
    users = [f"user{i:02}" for i in range(1, 26)]
    ips = [f"{['192.0.2', '198.51.100', '203.0.113'][i % 3]}.{1+i//3}" for i in range(50)]
    names = (users * (count // 25 + 1))[:count]
    sources = (ips * (count // 50 + 1))[:count]
    rng.shuffle(names)
    rng.shuffle(sources)
    rows = []
    for i in range(count):
        failed = i < failures
        # Spread 60% of failures among three ten-minute windows.
        if i < failures * 3 // 5:
            age = (3, 11, 19)[i % 3] * 3600000 + rng.randrange(600000)
        else:
            age = rng.randint(1, 86400000)
        stamp = end - timedelta(milliseconds=age)
        rows.append(dict(timestamp=stamp.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                         username=names[i], source_ip=sources[i], action="login",
                         status="failure" if failed else "success",
                         reason=rng.choice(["invalid_password", "account_locked", "expired_password"])
                         if failed else "authenticated", service="sample-portal"))
    rows.sort(key=lambda row: row["timestamp"])
    for slot, row in enumerate(rows, 1):
        row["event_id"] = f"sample-{slot:06}"
    return rows


def summary(rows):
    counts = Counter(r["status"] for r in rows)
    return dict(total=len(rows), success=counts["success"], failure=counts["failure"],
                users=len({r["username"] for r in rows}), ips=len({r["source_ip"] for r in rows}),
                earliest=rows[0]["timestamp"], latest=rows[-1]["timestamp"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=10000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output", type=Path, default=DEFAULT)
    parser.add_argument("--reference", type=datetime.fromisoformat)
    args = parser.parse_args()
    end = args.reference or datetime.now(timezone.utc)
    if args.count < 1 or end.tzinfo is None:
        parser.error("Use a positive count and a reference with a UTC offset")
    rows = generate(args.count, args.seed, end.astimezone(timezone.utc))
    dest = args.output.resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", dir=dest.parent, delete=False, encoding="utf-8", newline="\n") as f:
        for row in rows:
            print(json.dumps(row), file=f)
    Path(f.name).replace(dest)
    print(summary(rows), dest)
