"""Local username/password authentication."""

from __future__ import annotations

import re
from typing import Any

from werkzeug.security import check_password_hash, generate_password_hash

from ..database import get_db
from . import ANONYMOUS, Principal, normalize_role, principal_from_row


# The domain is dot-separated labels, none empty: only one way to match, so the check stays fast.
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s.]+(?:\.[^@\s.]+)+$")


def validate_email_registration(form: Any) -> list[str]:
    errors: list[str] = []
    email = str(form.get("email", "")).strip()
    # An email address is at most 254 characters; checking the length first keeps the regex fast.
    if len(email) > 254 or not EMAIL_RE.fullmatch(email):
        errors.append("email must be valid")
    return errors


def validate_registration_password(form: Any) -> list[str]:
    errors: list[str] = []
    password = str(form.get("password", ""))
    if len(password) < 10:
        errors.append("password must be at least 10 characters")
    confirmation = str(form.get("password_confirm", password))
    if password != confirmation:
        errors.append("password confirmation does not match")
    return errors


def create_local_user(
    username: str,
    email: str,
    password: str,
    *,
    role: str = "user",
    public_handle: str = "",
) -> int:
    from . import unique_public_handle

    db = get_db()
    cursor = db.execute(
        """
        INSERT INTO users(username, email, password_hash, role, public_handle)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            username.strip(),
            email.strip().lower(),
            generate_password_hash(password),
            normalize_role(role),
            unique_public_handle(public_handle),
        ),
    )
    db.commit()
    return int(cursor.lastrowid)


def authenticate_local_user(username: str, password: str) -> Principal:
    row = get_db().execute(
        """
        SELECT *
        FROM users
        WHERE username = ? OR email = ?
        """,
        (username.strip(), username.strip().lower()),
    ).fetchone()
    if row is None or not row["password_hash"]:
        return ANONYMOUS
    if not check_password_hash(str(row["password_hash"]), password):
        return ANONYMOUS
    return principal_from_row(row)
