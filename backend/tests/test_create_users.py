"""Creating accounts in bulk from a CSV (ADR 0084)."""

import csv
import io
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from app import create_users
from app.core.security import verify_password
from common.models import User


@pytest.fixture
def run(db, monkeypatch, capsys):
    monkeypatch.setattr(create_users, "SessionLocal", lambda: nullcontext(db))

    def _run(text, *argv):
        data = text if isinstance(text, bytes) else text.encode()
        stdin = SimpleNamespace(buffer=io.BytesIO(data))
        monkeypatch.setattr(create_users.sys, "stdin", stdin)
        code = create_users.main(list(argv))
        out, err = capsys.readouterr()
        return code, list(csv.DictReader(io.StringIO(out))), err

    return _run


def test_creates_accounts_and_generates_blank_passwords(db, run):
    code, issued, _ = run("username,password\np01,givenpass\n")
    assert code == 0 and issued == [
        {"username": "p01", "password": "givenpass", "language": "ja"}
    ]

    code, issued, _ = run("username,password\np02_,\np03_,\n")
    assert code == 0
    assert [row["username"] for row in issued] == ["p02_", "p03_"]
    assert issued[0]["password"] != issued[1]["password"]
    for row in issued:
        user = db.query(User).filter_by(username=row["username"]).one()
        assert verify_password(row["password"], user.hashed_password)


def test_accepts_an_excel_csv_and_a_username_only_header(run):
    code, issued, _ = run("\ufeffUsername\r\np01\r\n\r\n".encode())
    assert code == 0 and [row["username"] for row in issued] == ["p01"]


def test_language_column(db, run):
    code, issued, _ = run("username,language\np01,EN\np02,\n")
    assert code == 0 and [row["language"] for row in issued] == ["en", "ja"]
    assert db.query(User).filter_by(username="p01").one().language == "en"

    code, issued, err = run("username,language\np03,fr\n")
    assert code == 1 and issued == [] and "line 2: language" in err


def test_short_usernames_are_allowed(run):
    code, issued, _ = run("username\na\nb2\n")
    assert code == 0 and [row["username"] for row in issued] == ["a", "b2"]


def test_one_bad_row_creates_nothing_and_hides_passwords(db, run):
    db.add(User(username="taken", hashed_password="x"))
    db.commit()
    code, issued, err = run(
        "username,password\ngood,password123\nbad name,password123\n"
        "short,secret\ngood,password123\ntaken,\nextra,password123,x\n"
    )
    assert code == 1 and issued == []
    for expected in ("line 3: username", "line 4: password", "line 5: good", "line 7"):
        assert expected in err
    assert "taken is already registered" in err
    assert "secret" not in err and "password123" not in err
    assert db.query(User).count() == 1


def test_dry_run_creates_nothing(db, run):
    code, issued, err = run("username\np01\n", "--dry-run")
    assert code == 0 and issued == [] and "1 accounts can be created" in err
    assert db.query(User).count() == 0


@pytest.mark.parametrize(
    "text", ["", "p01,password123\n", "username,role\np01,x\n", "username\n", b"\xff"]
)
def test_rejects_unusable_input(db, run, text):
    code, issued, err = run(text)
    assert code == 1 and issued == [] and "No accounts were created" in err
    assert db.query(User).count() == 0


def test_a_broken_output_leaves_no_account(db, run, monkeypatch):
    def broken(*args, **kwargs):
        raise BrokenPipeError

    monkeypatch.setattr(create_users.csv, "writer", broken)
    with pytest.raises(BrokenPipeError):
        run("username\np01\n")
    db.rollback()
    assert db.query(User).count() == 0
