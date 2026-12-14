"""Create an account through an interactive operator session."""

import argparse
from getpass import getpass

from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from app.core.database import SessionLocal
from app.core.security import get_password_hash
from app.schemas.user import UserCreate
from common.models import User


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("username")
    username = parser.parse_args().username
    password = getpass("Password: ")
    if password != getpass("Repeat password: "):
        parser.error("Passwords differ")
    try:
        account = UserCreate(username=username, password=password)
    except ValidationError as exc:
        parser.error(str(exc.errors(include_input=False)))
    with SessionLocal() as db:
        db.add(
            User(username=account.username, hashed_password=get_password_hash(password))
        )
        try:
            db.commit()
        except IntegrityError:
            parser.error(
                "Account could not be created. Check for a duplicate username."
            )
    print("Account created")


if __name__ == "__main__":
    main()
