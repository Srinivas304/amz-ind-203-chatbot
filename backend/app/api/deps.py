from fastapi import HTTPException, Request, status
from jose import JWTError

from ..core.config import settings
from ..schemas.chat import CurrentUser
from ..services.auth_service import verify_token


async def get_current_user(request: Request) -> CurrentUser:
    """
    Extract and verify JWT from httpOnly cookie.
    Falls back to LITELLM_USER_ID in development for testing.
    """
    # Development-only hard override for local testing.
    if settings.ENVIRONMENT == "development" and settings.DEV_AUTH_OVERRIDE_EMAIL:
        return CurrentUser(email=settings.DEV_AUTH_OVERRIDE_EMAIL.strip().lower())

    # Try to get token from httpOnly cookie
    token = request.cookies.get("access_token")
    
    if token:
        try:
            payload = verify_token(token)
            user_id = payload.get("sub")
            email = payload.get("email")
            
            if user_id and email:
                return CurrentUser(id=user_id, email=email)
        except JWTError:
            pass  # Fall through to development fallback
    
    # Development fallback for testing
    if settings.ENVIRONMENT == "development" and settings.LITELLM_USER_ID:
        return CurrentUser(email=settings.LITELLM_USER_ID)
    
    # Check request.state for backward compatibility (e.g., if middleware sets it)
    state_user = getattr(request.state, "current_user", None)
    if state_user:
        if isinstance(state_user, dict):
            email = state_user.get("email")
            user_id = state_user.get("id")
        else:
            email = getattr(state_user, "email", None)
            user_id = getattr(state_user, "id", None)
        
        if email:
            return CurrentUser(id=user_id, email=email)
    
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"error": "unauthorized", "message": "Authentication required"},
    )
