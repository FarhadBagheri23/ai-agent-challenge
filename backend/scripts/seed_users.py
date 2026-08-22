"""Create (or reset) the two demo accounts.

    SEED_PASSWORD='...' SEED_DEMO_PASSWORD='...' PYTHONPATH=. uv run python scripts/seed_users.py

Passwords come from the environment and are never written down here. A literal
in this file would be a literal in the repository, in every clone of it, and in
the terminal scrollback of whoever ran it - and `security.md` is unambiguous
about that. Nothing is printed except the email and whether the row was new.

Idempotent: running it again resets the passwords rather than failing on the
unique index, which is what you want ten minutes before a demo.
"""

import asyncio
import os
import sys

from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import hash_password
from app.db.models import User
from app.db.session import get_sessionmaker
from app.ingestion.liara import DOCS_TENANT

# Both accounts read the same corpus - they are two clients of the same public
# Liara documentation. What separates them is their principal id, which keys
# their conversation memory, their uploads and their quota.
ACCOUNTS = [
    ("farhadbagheri1122@gmail.com", "Farhad Bagheri", "SEED_PASSWORD"),
    ("sara.mohammadi@example.com", "Sara Mohammadi", "SEED_DEMO_PASSWORD"),
]


async def main() -> int:
    missing = [variable for _, _, variable in ACCOUNTS if not os.environ.get(variable)]
    if missing:
        print(f"set {' and '.join(missing)} first - passwords are never stored in this file")
        return 1

    settings = get_settings()
    factory = get_sessionmaker(settings.database_url, settings.debug)

    async with factory() as session:
        for email, display_name, variable in ACCOUNTS:
            password = os.environ[variable]
            user = await session.scalar(select(User).where(User.email == email))
            if user is None:
                session.add(
                    User(
                        email=email,
                        password_hash=hash_password(password),
                        display_name=display_name,
                        tenant_id=DOCS_TENANT,
                    )
                )
                print(f"created  {email}")
            else:
                user.password_hash = hash_password(password)
                user.display_name = display_name
                print(f"reset    {email}")
        await session.commit()

    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
