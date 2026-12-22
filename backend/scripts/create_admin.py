"""Create the first administrator.

    make admin EMAIL=you@company.com NAME="الاسم بالعربي"

The password is read from ``ADMIN_PASSWORD`` or asked for interactively (never pass it
as an argument: it would land in shell history). The account must change it at first
sign-in.
"""

from __future__ import annotations

import argparse
import getpass
import os

from pydantic import TypeAdapter, ValidationError

from app.core.errors import ValidationFailed
from app.core.permissions import Role
from app.core.security import hash_password, validate_password_strength
from app.modules.users.models import User
from app.modules.users.repository import UserRepository
from app.modules.users.schemas import Email
from scripts._runner import run, script_session


def _password(email: str) -> str:
    password = os.environ.get("ADMIN_PASSWORD") or getpass.getpass("Temporary password: ")
    validate_password_strength(password, email=email)
    return password


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--email", required=True)
    parser.add_argument("--name-ar", required=True, help="Full name in Arabic")
    parser.add_argument("--name-en", default=None)
    args = parser.parse_args()

    try:
        email = TypeAdapter(Email).validate_python(args.email)
        password = _password(email)
    except (ValidationError, ValidationFailed) as exc:
        print(f"error: {exc}")
        return 2

    async with script_session("create_admin") as session:
        if await UserRepository(session).email_taken(email):
            print(f"error: a user with {email} already exists")
            return 1
        session.add(
            User(
                email=email,
                full_name_ar=args.name_ar.strip(),
                full_name_en=(args.name_en or "").strip() or None,
                password_hash=hash_password(password),
                role=Role.ADMIN,
                must_change_password=True,
            )
        )
        await session.commit()
    print(f"admin {email} created; sign in and change the password")
    return 0


if __name__ == "__main__":
    run(main())
