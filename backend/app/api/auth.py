"""Authentication API router."""
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.config import settings
from .deps import get_current_user
from ..db.session import get_db
from ..schemas.auth import UserCreate, UserLogin, UserResponse
from ..schemas.chat import CurrentUser
from ..services.auth_service import (
    register_user,
    login_user,
    create_access_token,
    get_or_create_google_user,
    get_user_by_identity,
)


router = APIRouter(prefix="/auth", tags=["auth"])


def _google_client_id() -> str:
    return (settings.GOOGLE_CLIENT_ID or "").strip()


def _google_client_secret() -> str:
    return (settings.GOOGLE_CLIENT_SECRET or "").strip()


def _frontend_redirect_url(frontend_redirect: str | None) -> str:
    return frontend_redirect or "http://localhost:5175"


def _set_token_cookie(response: Response, token: str) -> None:
    """Set JWT token in httpOnly cookie."""
    response.set_cookie(
        key="access_token",
        value=token,
        httponly=True,
        secure=settings.ENVIRONMENT != "development",  # secure=False in dev, True in prod
        samesite="lax",
        max_age=settings.JWT_EXPIRE_MINUTES * 60,
    )


@router.post("/register", response_model=UserResponse, status_code=201)
async def register(
    user_data: UserCreate,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> UserResponse:
    """
    Register a new user.
    
    Returns:
        201: User created successfully (token set in cookie)
        400: Email already registered
    """
    try:
        user = await register_user(user_data.email, user_data.password, db)
        # Create JWT token and set in cookie
        token = create_access_token(user.id, user.email)
        _set_token_cookie(response, token)
        return user
    except ValueError as e:
        raise HTTPException(
            status_code=400,
            detail={"error": "registration_failed", "message": str(e)},
        )
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail={"error": "unexpected", "message": str(e)},
        )


@router.post("/login", response_model=UserResponse)
async def login(
    credentials: UserLogin,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> UserResponse:
    """
    Login user and return access token via httpOnly cookie.
    
    Returns:
        200: Login successful (token set in cookie)
        401: Invalid credentials
    """
    try:
        user = await login_user(credentials.email, credentials.password, db)
        # Create JWT token and set in cookie
        token = create_access_token(user.id, user.email)
        _set_token_cookie(response, token)
        return user
    except ValueError as e:
        raise HTTPException(
            status_code=401,
            detail={"error": "invalid_credentials", "message": str(e)},
        )
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail={"error": "unexpected", "message": str(e)},
        )


@router.get("/me", response_model=UserResponse)
async def me(
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> UserResponse:
    """Return the authenticated user from the current cookie session."""
    try:
        is_dev_override = settings.ENVIRONMENT == "development" and bool(settings.DEV_AUTH_OVERRIDE_EMAIL)
        if not request.cookies.get("access_token") and not is_dev_override:
            raise HTTPException(
                status_code=401,
                detail={"error": "unauthorized", "message": "Authentication required"},
            )
        return await get_user_by_identity(current_user.id, current_user.email, db)
    except ValueError as e:
        if settings.ENVIRONMENT == "development" and settings.DEV_AUTH_OVERRIDE_EMAIL:
            return await get_or_create_google_user(current_user.email, db)
        raise HTTPException(
            status_code=401,
            detail={"error": "unauthorized", "message": str(e)},
        )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail={"error": "unexpected", "message": str(e)},
        )


@router.post("/logout")
async def logout(response: Response) -> dict:
    """
    Logout user (clear httpOnly cookie).
    
    Returns:
        200: Logout successful
    """
    response.delete_cookie(key="access_token", samesite="lax")
    return {"message": "Logged out successfully"}


@router.get("/google/login")
async def google_login(
    frontend_redirect: str | None = Query(default=None),
) -> RedirectResponse:
    """Start Google OAuth login."""
    client_id = _google_client_id()
    if not client_id or not _google_client_secret():
        raise HTTPException(
            status_code=503,
            detail={"error": "google_oauth_unavailable", "message": "Google OAuth is not configured"},
        )

    query = urlencode(
        {
            "client_id": client_id,
            "redirect_uri": settings.GOOGLE_REDIRECT_URI,
            "response_type": "code",
            "scope": "openid email profile",
            "access_type": "online",
            "prompt": "select_account",
            "state": _frontend_redirect_url(frontend_redirect),
        }
    )
    return RedirectResponse(url=f"https://accounts.google.com/o/oauth2/v2/auth?{query}")


@router.get("/google/callback")
async def google_callback(
    request: Request,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
) -> RedirectResponse:
    """Handle Google OAuth callback, then sign the user in via JWT cookie."""
    frontend_redirect = _frontend_redirect_url(state)

    if error or not code:
        redirect_target = f"{frontend_redirect}?auth_error={error or 'google_login_failed'}"
        return RedirectResponse(url=redirect_target)

    try:
        async with httpx.AsyncClient(timeout=15) as client:
            token_response = await client.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "code": code,
                    "client_id": _google_client_id(),
                    "client_secret": _google_client_secret(),
                    "redirect_uri": settings.GOOGLE_REDIRECT_URI,
                    "grant_type": "authorization_code",
                },
            )
            token_response.raise_for_status()
            token_data = token_response.json()

            userinfo_response = await client.get(
                "https://openidconnect.googleapis.com/v1/userinfo",
                headers={"Authorization": f"Bearer {token_data['access_token']}"},
            )
            userinfo_response.raise_for_status()
            userinfo = userinfo_response.json()

        email = (userinfo.get("email") or "").strip().lower()
        if not email or not userinfo.get("email_verified"):
            raise ValueError("Google account email is not verified")

        if not email.endswith("@amzur.com"):
            raise ValueError("Google login is only available for Amzur employee accounts")

        user = await get_or_create_google_user(email, db)
        token = create_access_token(user.id, user.email)

        response = RedirectResponse(url=frontend_redirect)
        _set_token_cookie(response, token)
        return response
    except Exception as exc:
        redirect_target = f"{frontend_redirect}?auth_error={str(exc)}"
        return RedirectResponse(url=redirect_target)
