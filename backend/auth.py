"""Checks the Cognito token sent with every request."""

import os
from functools import lru_cache

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

REQUIRED_GROUP = "Fraud_Analyst"
bearer = HTTPBearer(auto_error=False)


@lru_cache
def _keys():
    """Cognito's public keys, used to check that it really signed the token."""
    return jwt.PyJWKClient(os.environ["COGNITO_ISSUER"] + "/.well-known/jwks.json")


def require_analyst(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> str:
    """Returns the username. 401: not signed in. 403: signed in, but not allowed."""
    if credentials is None:
        raise HTTPException(401, "Sign in first")
    try:
        claims = jwt.decode(
            credentials.credentials,
            _keys().get_signing_key_from_jwt(credentials.credentials).key,
            algorithms=["RS256"],
            issuer=os.environ["COGNITO_ISSUER"],
            options={"require": ["exp", "iss"]},
        )
    except jwt.PyJWKClientConnectionError as error:
        raise HTTPException(503, "Could not reach Cognito to check the sign-in") from error
    except jwt.PyJWTError as error:
        raise HTTPException(401, "Sign-in is invalid or has expired") from error

    # Must be an access token that Cognito issued for this app.
    if claims.get("token_use") != "access" or claims.get("client_id") != os.environ["COGNITO_CLIENT_ID"]:
        raise HTTPException(401, "Sign-in is not valid for this app")
    if REQUIRED_GROUP not in claims.get("cognito:groups", []):
        raise HTTPException(403, f"Only the {REQUIRED_GROUP} role can do this")
    return claims["username"]
