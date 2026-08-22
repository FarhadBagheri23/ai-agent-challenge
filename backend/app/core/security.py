"""Password hashing, and nothing else.

argon2id is what `security.md` requires and what OWASP recommends. The cost
parameters are argon2-cffi's own defaults, which track that guidance - choosing
our own numbers here would be inventing crypto by a slower route.
"""

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """False for every failure, never an exception.

    A caller that has to catch three exception types to ask "is this the right
    password" eventually forgets one, and a missed `except` on this path is an
    unhandled 500 at best and an open door at worst. Fail closed, once, here.
    """
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


# A real hash of a value nobody can log in with, verified against when the email
# does not exist. Without it, a missing user answers in ~0.2ms and a real one in
# ~50ms, and that gap is a free list of who has an account. Computed once at
# import, which costs one hash at boot.
UNKNOWN_USER_HASH = hash_password("no-user-has-this-password")
