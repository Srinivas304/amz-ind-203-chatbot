"""Authentication service for user registration and login."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from passlib.context import CryptContext
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from jose import JWTError, jwt

from app.core.config import settings
from app.models.user import User
from app.schemas.auth import UserResponse


# Password hashing context - use argon2 for new hashes, support bcrypt for backward compatibility
pwd_context = CryptContext(
    schemes=["argon2", "bcrypt"],
    deprecated="auto",
)


async def register_user(email: str, password: str, db: AsyncSession) -> UserResponse:
    """
    Register a new user with email and password.
    
    Args:
        email: User email address
        password: Plain text password
        db: Database session
        
    Returns:
        UserResponse object
        
    Raises:
        ValueError: If user already exists
    """
    # Check if user exists
    stmt = select(User).where(User.email == email)
    result = await db.execute(stmt)
    existing_user = result.scalar_one_or_none()
    
    if existing_user:
        raise ValueError(f"User with email {email} already exists")
    
    # Hash password (argon2 handles passwords of any length)
    hashed_password = pwd_context.hash(password)
    
    # Create new user
    new_user = User(
        id=str(uuid4()),
        email=email,
        hashed_password=hashed_password,
        created_at=datetime.utcnow(),
    )
    
    db.add(new_user)
    await db.commit()
    await db.refresh(new_user)
    
    return UserResponse.model_validate(new_user)


async def login_user(email: str, password: str, db: AsyncSession) -> UserResponse:
    """
    Authenticate a user and return their data.
    
    Args:
        email: User email address
        password: Plain text password
        db: Database session
        
    Returns:
        UserResponse object if credentials are valid
        
    Raises:
        ValueError: If user not found or password is invalid
    """
    # Fetch user by email
    stmt = select(User).where(User.email == email)
    result = await db.execute(stmt)
    user = result.scalar_one_or_none()
    
    if not user:
        raise ValueError(f"User with email {email} not found")
    
    # Verify password (argon2 and bcrypt both work with pwd_context)
    if not user.hashed_password or not pwd_context.verify(password, user.hashed_password):
        raise ValueError("Invalid credentials")
    
    return UserResponse.model_validate(user)


async def get_user_by_identity(
    user_id: str | None,
    email: str,
    db: AsyncSession,
) -> UserResponse:
    """Fetch a user by JWT identity fields."""
    stmt = select(User).where(User.email == email)

    if user_id:
        stmt = select(User).where(User.id == user_id)

    result = await db.execute(stmt)
    user = result.scalar_one_or_none()

    if not user:
        raise ValueError("User not found")

    return UserResponse.model_validate(user)


async def get_or_create_google_user(email: str, db: AsyncSession) -> UserResponse:
    """Fetch or create a Google-authenticated employee account."""
    stmt = select(User).where(User.email == email)
    result = await db.execute(stmt)
    user = result.scalar_one_or_none()

    if user:
        return UserResponse.model_validate(user)

    new_user = User(
        id=str(uuid4()),
        email=email,
        hashed_password=None,
        created_at=datetime.utcnow(),
    )

    db.add(new_user)
    await db.commit()
    await db.refresh(new_user)
    return UserResponse.model_validate(new_user)


def create_access_token(user_id: str, email: str) -> str:
    """
    Create JWT access token.
    
    Args:
        user_id: User ID
        email: User email
        
    Returns:
        JWT token string
    """
    payload = {
        "sub": user_id,
        "email": email,
        "iat": datetime.now(timezone.utc),
        "exp": datetime.now(timezone.utc) + timedelta(minutes=settings.JWT_EXPIRE_MINUTES),
    }
    
    encoded_jwt = jwt.encode(
        payload,
        settings.SECRET_KEY,
        algorithm="HS256",
    )
    
    return encoded_jwt


def verify_token(token: str) -> dict:
    """
    Verify JWT token and return payload.
    
    Args:
        token: JWT token string
        
    Returns:
        Token payload dict
        
    Raises:
        JWTError: If token is invalid or expired
    """
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=["HS256"],
        )
        return payload
    except JWTError:
        raise
