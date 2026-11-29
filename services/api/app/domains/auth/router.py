from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import settings
from app.core.errors import Unauthorized
from app.core.security import create_access_token
from app.db.session import get_session
from app.domains.auth import service
from app.domains.auth.models import User
from app.domains.auth.schemas import LoginRequest, RegisterRequest, TokenResponse, UserRead

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/register",
    status_code=status.HTTP_201_CREATED,
    response_model=UserRead,
    summary="Create a customer account",
)
async def register(payload: RegisterRequest, session: AsyncSession = Depends(get_session)) -> User:
    return await service.register(session, email=payload.email, password=payload.password)


@router.post("/login", response_model=TokenResponse, summary="Exchange credentials for a token")
async def login(
    payload: LoginRequest, session: AsyncSession = Depends(get_session)
) -> TokenResponse:
    user = await service.authenticate(session, email=payload.email, password=payload.password)
    if user is None:
        raise Unauthorized("invalid email or password")
    return TokenResponse(
        access_token=create_access_token(user.id, user.role.value),
        expires_in=settings.jwt_access_ttl_minutes * 60,
    )


@router.get("/me", response_model=UserRead, summary="The authenticated user")
async def me(user: User = Depends(get_current_user)) -> User:
    return user
