"""Write the record of study chats as JSON, and their counts as one CSV (ADR 0072).

python -m app.study_export --responses responses.csv --column "チャットID" --out DIR
python -m app.study_export --chat 12 --chat 13 --out DIR

Reads the database in a read-only transaction. Repeat --column when the form
asks for one chat per task: summary.csv then has a row per response and column.
"""

import argparse
import csv
import io
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.core.database import SessionLocal
from app.services import study_export


@dataclass
class Row:
    """One line of summary.csv: the chats one response named in one column."""

    chat_ids: List[int]
    response: List[str] = field(default_factory=list)
    column: Optional[str] = None
    unreadable: bool = False


def read_responses(
    path: Path, columns: List[str]
) -> tuple[List[str], List[Row], List[str]]:
    """The response header, a row per response and column, and cells to check by eye."""
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp932")  # saved again by Excel on a Japanese system
    header, *lines = list(csv.reader(io.StringIO(text, newline=""))) or [[]]
    missing = [name for name in columns if name not in header]
    if missing:
        raise ValueError(f"No column {missing} in {path}. Columns: {header}")
    rows, unreadable = [], []
    for number, line in enumerate(lines, start=1):
        if not any(cell.strip() for cell in line):
            continue
        response = (line + [""] * len(header))[: len(header)]
        for name in columns:
            cell = response[header.index(name)]
            parsed = study_export.parse_chat_ids(cell)
            rows.append(Row(parsed.ids, response, name, parsed.unreadable))
            if parsed.unreadable:
                unreadable.append(f"response {number}, {name}: {cell!r}")
    return header, rows, unreadable


def _joined(values) -> str:
    return " ".join(str(value) for value in values if value is not None)


def write_summary(
    path: Path, header: List[str], rows: List[Row], records: Dict[int, Dict[str, Any]]
) -> None:
    """One line per row. Written by position: a response column may have any name."""
    by_row = [[records[i] for i in row.chat_ids if i in records] for row in rows]
    counts = [study_export.summarize(found) for found in by_row]
    tools = sorted({name for count in counts for name in count["tools"]})
    names = [name for name in study_export.summarize([]) if name != "tools"]
    # utf-8-sig: without the BOM, Excel reads the file as cp932.
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            header
            + ["chat_column"] * bool(header)
            + ["chat_ids", "unknown_chat_ids", "unreadable_chat_id"]
            + ["presentation_mode", "network"]
            + names
            + [f"tool:{name}" for name in tools]
        )
        for row, found, count in zip(rows, by_row, counts, strict=True):
            unknown = [i for i in row.chat_ids if i not in records]
            modes = dict.fromkeys(record["presentation_mode"] for record in found)
            networks = dict.fromkeys(r["network"]["root_name"] for r in found)
            # A row without a chat (the Gephi condition) has no counts, not zeros.
            values = [count[name] for name in names] if found else [""] * len(names)
            calls = [count["tools"][name] for name in tools] if found else []
            writer.writerow(
                row.response
                + [row.column] * bool(header)
                + [_joined(row.chat_ids), _joined(unknown), row.unreadable or ""]
                + [_joined(modes), _joined(networks)]
                + values
                + (calls or [""] * len(tools))
            )


def export(db, header: List[str], rows: List[Row], out: Path) -> Dict[str, List[int]]:
    """Write every file; returns the chats found, unknown and named twice."""
    named = [chat_id for row in rows for chat_id in row.chat_ids]
    found = study_export.existing_chats(db, named)
    records = {chat_id: study_export.chat_record(db, chat_id) for chat_id in found}
    out.mkdir(parents=True, exist_ok=True)
    for chat_id, record in records.items():
        text = json.dumps(record, ensure_ascii=False, indent=2)
        (out / f"chat-{chat_id}.json").write_text(text + "\n", encoding="utf-8")
    write_summary(out / "summary.csv", header, rows, records)
    distinct = list(dict.fromkeys(named))
    return {
        "found": found,
        "unknown": [i for i in distinct if i not in records],
        "repeated": [i for i in distinct if named.count(i) > 1],
    }


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--responses", type=Path, help="CSV downloaded from the form")
    source.add_argument("--chat", type=int, action="append", help="repeatable")
    parser.add_argument(
        "--column",
        action="append",
        help="header of a column with chat IDs; repeatable, with --responses",
    )
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if bool(args.responses) != bool(args.column):
        parser.error("--responses and --column go together")

    header: List[str] = []
    unreadable: List[str] = []
    if args.responses:
        try:
            header, rows, unreadable = read_responses(args.responses, args.column)
        except (OSError, ValueError) as error:
            parser.error(str(error))
    else:
        rows = [Row([chat_id]) for chat_id in dict.fromkeys(args.chat)]

    with SessionLocal() as db:
        # Postgres refuses any write in this transaction.
        db.connection(execution_options={"postgresql_readonly": True})
        result = export(db, header, rows, args.out)

    print(f"{len(result['found'])} chats, {len(rows)} rows -> {args.out}")
    for chat_id in result["unknown"]:
        print(f"warning: chat {chat_id} does not exist", file=sys.stderr)
    for chat_id in result["repeated"]:
        print(f"warning: chat {chat_id} is named more than once", file=sys.stderr)
    for cell in unreadable:
        print(f"warning: no chat ID in {cell}", file=sys.stderr)


if __name__ == "__main__":
    main()
