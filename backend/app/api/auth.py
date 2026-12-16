from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.utils import user_dict
from app.core.database import get_db
from app.core.deps import audit, get_current_user
from app.core.security import create_access_token, hash_password, verify_password
from app.models import User
from app.schemas import LoginRequest, PasswordChange, ProfileUpdate, RegisterRequest, TokenResponse

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


def _token_response(user: User) -> TokenResponse:
    return TokenResponse(access_token=create_access_token(user.id, user.role), user=user_dict(user))


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, request: Request, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    if db.query(User).filter(func.lower(User.email) == email).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with this email already exists. Please log in.")
    user = User(email=email, full_name=payload.full_name.strip(), organization=payload.organization.strip(), password_hash=hash_password(payload.password), role="user")
    db.add(user)
    db.commit()
    db.refresh(user)
    audit(db, request, "auth.register", "user", user.id, user_id=user.id)
    db.commit()
    return _token_response(user)


def _login(email: str, password: str, request: Request, db: Session) -> TokenResponse:
    normalized = email.strip().lower()
    user = db.query(User).filter(func.lower(User.email) == normalized).first()
    if user is None or not verify_password(password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect email or password.", headers={"WWW-Authenticate": "Bearer"})
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This account has been deactivated. Contact an administrator.")
    user.last_login_at = datetime.now(timezone.utc)
    audit(db, request, "auth.login", "user", user.id, user_id=user.id)
    db.commit()
    return _token_response(user)


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    return _login(payload.email, payload.password, request, db)


@router.post("/token", response_model=TokenResponse, include_in_schema=True)
def token(form: OAuth2PasswordRequestForm = Depends(), request: Request = None, db: Session = Depends(get_db)):
    """OAuth2 password flow for the Swagger 'Authorize' button (username = email)."""
    return _login(form.username, form.password, request, db)


@router.get("/me")
def me(user: User = Depends(get_current_user)):
    return user_dict(user)


@router.patch("/me")
def update_me(payload: ProfileUpdate, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if payload.full_name is not None:
        user.full_name = payload.full_name.strip()
    if payload.organization is not None:
        user.organization = payload.organization.strip()
    audit(db, request, "profile.update", "user", user.id, user_id=user.id)
    db.commit()
    db.refresh(user)
    return user_dict(user)


@router.post("/change-password")
def change_password(payload: PasswordChange, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not verify_password(payload.current_password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="The current password is incorrect.")
    if payload.current_password == payload.new_password:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="The new password must be different from the current password.")
    user.password_hash = hash_password(payload.new_password)
    audit(db, request, "profile.change_password", "user", user.id, user_id=user.id)
    db.commit()
    return {"message": "Password changed successfully."}
