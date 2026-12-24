"""Create accounts from a CSV on stdin; print the issued credentials as CSV.

The input has a header row with `username` and, optionally, `password` and
`language` (`ja` or `en`). A blank password is generated and a blank language is
`ja`. Any bad row stops the run before an account is created.
Errors go to stderr, so stdout can be redirected to a file (ADR 0084).
"""

import argparse
import csv
import io
import secrets
import sys

from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from app.core.database import SessionLocal
from app.core.security import get_password_hash
from app.schemas.user import UserCreate
from common.models import User

# Read off paper by participants, so no look-alikes (0/O, 1/l/I); no symbols, so
# a spreadsheet never takes a password for a formula.
PASSWORD_ALPHABET = "abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
PASSWORD_LENGTH = 12
COLUMNS = ("username", "password", "language")


def generate_password() -> str:
    return "".join(secrets.choice(PASSWORD_ALPHABET) for _ in range(PASSWORD_LENGTH))


def parse_accounts(text: str) -> tuple[list[UserCreate], list[str]]:
    """The accounts in the CSV, and one message per problem.

    Messages never quote a password.
    """
    reader = csv.DictReader(io.StringIO(text, newline=""))
    header = [(name or "").strip().lower() for name in reader.fieldnames or []]
    if "username" not in header:
        return [], ["The first row must be a header: username,password,language"]
    unknown = [name for name in header if name not in COLUMNS]
    if unknown or len(set(header)) != len(header):
        return [], [f"The header may only have the columns {', '.join(COLUMNS)}"]
    reader.fieldnames = header

    accounts: list[UserCreate] = []
    errors: list[str] = []
    first_line: dict[str, int] = {}
    for row in reader:
        line = reader.line_num
        if None in row:
            errors.append(f"line {line}: too many columns; quote values with a comma")
            continue
        username = (row["username"] or "").strip()
        password = row.get("password") or ""
        language = (row.get("language") or "").strip().lower()
        if not username and not password.strip() and not language:
            continue
        try:
            account = UserCreate(
                username=username,
                password=password if password.strip() else generate_password(),
                language=language or "ja",
            )
        except ValidationError as exc:
            for detail in exc.errors(include_input=False):
                errors.append(f"line {line}: {detail['loc'][0]}: {detail['msg']}")
            continue
        if username in first_line:
            errors.append(
                f"line {line}: {username} is already on line {first_line[username]}"
            )
            continue
        first_line[username] = line
        accounts.append(account)
    if not accounts and not errors:
        errors.append("The CSV has no accounts")
    return accounts, errors


def fail(errors: list[str]) -> int:
    for error in errors:
        print(error, file=sys.stderr)
    print("No accounts were created.", file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dry-run", action="store_true", help="check the CSV without creating accounts"
    )
    dry_run = parser.parse_args(argv).dry_run

    try:
        # utf-8-sig: Excel's "CSV UTF-8" starts with a byte order mark.
        text = sys.stdin.buffer.read().decode("utf-8-sig")
        accounts, errors = parse_accounts(text)
    except (UnicodeDecodeError, csv.Error) as exc:
        return fail([f"The input is not a readable UTF-8 CSV ({type(exc).__name__})"])

    with SessionLocal() as db:
        names = [account.username for account in accounts]
        taken = db.query(User.username).filter(User.username.in_(names))
        errors += [f"{name} is already registered" for (name,) in taken]
        if errors:
            return fail(errors)
        if dry_run:
            print(f"{len(accounts)} accounts can be created.", file=sys.stderr)
            return 0
        db.add_all(
            User(
                username=account.username,
                hashed_password=get_password_hash(account.password),
                language=account.language,
            )
            for account in accounts
        )
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            return fail(["A username was registered meanwhile; run this again"])
        # Written before the commit: if stdout is broken, no account is left
        # behind with a password nobody has seen.
        writer = csv.writer(sys.stdout, lineterminator="\n")
        writer.writerow(COLUMNS)
        writer.writerows(
            [getattr(account, column) for column in COLUMNS] for account in accounts
        )
        sys.stdout.flush()
        db.commit()
    print(f"{len(accounts)} accounts created.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
