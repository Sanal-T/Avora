from datetime import datetime, timedelta, timezone
from typing import Any
from secrets import token_urlsafe
from threading import Lock
from time import time
import bcrypt

from app.core.config import get_settings

settings = get_settings()

try:
    import jwt
    from jwt.exceptions import InvalidTokenError as JWTError
except ModuleNotFoundError as exc:
    # Existing LAN installs may still have only python-jose until dependencies refresh.
    if exc.name != "jwt" or settings.app_env.lower() == "production":
        raise
    from jose import JWTError, jwt


def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))
    except Exception:
        return False


def get_password_hash(password: str) -> str:
    pwd_bytes = password.encode("utf-8")
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(pwd_bytes, salt).decode("utf-8")


# One API process per deployment. Store the credential version only on the server.
_sessions: dict[str, tuple[float, str]] = {}
_session_lock = Lock()


def revoke_session(token: str) -> None:
    payload = decode_access_token(token)
    if payload and 'jti' in payload:
        with _session_lock:
            _sessions.pop(payload['jti'], None)


def session_valid(payload: dict[str, Any], password_hash: str) -> bool:
    session_id = payload.get('jti')
    if session_id is None:
        # Existing LAN tokens expire normally. Production requires a fresh login.
        return settings.app_env.lower() != 'production'
    with _session_lock:
        session = _sessions.get(session_id)
    return bool(session and session[0] > time() and session[1] == password_hash)


def create_access_token(subject: str | Any, expires_delta: timedelta | None = None,
                        extra_claims: dict[str, Any] | None = None, *, password_hash: str | None = None) -> str:
    now = datetime.now(timezone.utc)
    if expires_delta:
        expire = now + expires_delta
    else:
        expire = now + timedelta(minutes=settings.access_token_expire_minutes)

    to_encode: dict[str, Any] = {"sub": str(subject), "exp": expire, "iat": now}
    if extra_claims:
        to_encode.update(extra_claims)

    if password_hash is not None:
        session_id = token_urlsafe(32)
        to_encode['jti'] = session_id
        with _session_lock:
            for key, (expiry, _) in list(_sessions.items()):
                if expiry <= now.timestamp():
                    del _sessions[key]
            _sessions[session_id] = (expire.timestamp(), password_hash)

    encoded_jwt = jwt.encode(to_encode, settings.secret_key, algorithm=settings.algorithm)
    return encoded_jwt


def decode_access_token(token: str) -> dict[str, Any] | None:
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
        return payload
    except JWTError:
        return None
