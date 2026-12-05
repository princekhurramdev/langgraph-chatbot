"""
Login with Supabase Auth.

The React app signs the user in with Supabase (email + password) and sends the session's access
token with every API request (Authorization: Bearer <token>). The server checks the token here:

1. Supabase signs tokens with a key pair; its public keys are published at
   {SUPABASE_URL}/auth/v1/.well-known/jwks.json, so the token can be checked locally.
2. Projects that still sign with the old shared secret have no public keys; then the server asks
   Supabase who the token belongs to ({SUPABASE_URL}/auth/v1/user) and remembers the answer briefly.
"""

import hashlib
import threading
import time
from dataclasses import dataclass

import httpx
import jwt

ASYMMETRIC_ALGORITHMS = ["ES256", "RS256", "EdDSA"]
LOOKUP_CACHE_SECONDS = 60


class AuthError(Exception):
    """The request has no valid sign-in."""


@dataclass(frozen=True)
class User:
    id: str
    email: str | None = None


class SupabaseAuth:
    def __init__(self, url: str, publishable_key: str):
        self.url = url.rstrip("/")
        self.publishable_key = publishable_key
        self._jwks = jwt.PyJWKClient(f"{self.url}/auth/v1/.well-known/jwks.json", cache_keys=True, lifespan=3600)
        self._lookups: dict[str, tuple[float, User]] = {}
        self._lock = threading.Lock()

    def verify(self, token: str) -> User:
        if not token:
            raise AuthError("Sign in to continue.")
        try:
            header = jwt.get_unverified_header(token)
        except jwt.InvalidTokenError as error:
            raise AuthError("Your sign-in is not valid. Please sign in again.") from error

        if header.get("alg") in ASYMMETRIC_ALGORITHMS:
            try:
                key = self._jwks.get_signing_key_from_jwt(token)
                claims = jwt.decode(token, key, algorithms=ASYMMETRIC_ALGORITHMS, audience="authenticated")
                return User(id=claims["sub"], email=claims.get("email"))
            except jwt.ExpiredSignatureError as error:
                raise AuthError("Your session has expired. Please sign in again.") from error
            except jwt.PyJWKClientError:
                pass  # no matching public key: ask Supabase instead
            except jwt.InvalidTokenError as error:
                raise AuthError("Your sign-in is not valid. Please sign in again.") from error
        return self._lookup(token)

    def _lookup(self, token: str) -> User:
        """Ask Supabase who the token belongs to (cached briefly so each request isn't a round trip)."""
        cache_key = hashlib.sha256(token.encode()).hexdigest()
        now = time.monotonic()
        with self._lock:
            cached = self._lookups.get(cache_key)
            if cached and now - cached[0] < LOOKUP_CACHE_SECONDS:
                return cached[1]
        try:
            response = httpx.get(
                f"{self.url}/auth/v1/user",
                headers={"apikey": self.publishable_key, "Authorization": f"Bearer {token}"},
                timeout=10,
            )
        except httpx.HTTPError as error:
            raise AuthError("Could not reach the sign-in service. Try again in a moment.") from error
        if response.status_code != 200:
            raise AuthError("Your session has expired. Please sign in again.")
        body = response.json()
        user = User(id=body["id"], email=body.get("email"))
        with self._lock:
            self._lookups = {k: v for k, v in self._lookups.items() if now - v[0] < LOOKUP_CACHE_SECONDS}
            self._lookups[cache_key] = (now, user)
        return user
