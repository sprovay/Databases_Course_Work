from datetime import datetime, timedelta, timezone
from secrets import token_urlsafe

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

hasher = PasswordHasher()
dummy_hash = hasher.hash(token_urlsafe(24))


def hash_password(password):
    return hasher.hash(password)


def verify_password(encoded, password):
    try:
        return hasher.verify(encoded, password)
    except (VerificationError, InvalidHashError):
        return False


def issue_token(user_id, secret):
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {"sub": str(user_id), "iat": now, "exp": now + timedelta(hours=2), "iss": "online-cinema"},
        secret,
        algorithm="HS256",
    )


def read_token(token, secret):
    claims = jwt.decode(
        token, secret, algorithms=["HS256"], issuer="online-cinema",
        options={"require": ["sub", "exp", "iat", "iss"]},
    )
    return int(claims["sub"])
