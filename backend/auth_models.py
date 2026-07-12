from pydantic import BaseModel, EmailStr, Field
from typing import Optional
from datetime import datetime

class User(BaseModel):
    user_id: str
    email: EmailStr
    name: str
    picture: Optional[str] = None
    # 'user' (default) atau 'admin'. Lihat auth_service.py -- akun baru
    # otomatis jadi 'admin' HANYA kalau emailnya ada di env var ADMIN_EMAILS
    # (daftar email dipisah koma), supaya tidak ada cara sembarang orang
    # mendaftar sbg admin lewat endpoint publik /auth/register.
    role: str = "user"
    created_at: datetime = Field(default_factory=lambda: datetime.utcnow())

class UserSession(BaseModel):
    user_id: str
    session_token: str
    expires_at: datetime
    created_at: datetime = Field(default_factory=lambda: datetime.utcnow())

class LoginRequest(BaseModel):
    email: EmailStr
    password: str

class RegisterRequest(BaseModel):
    email: EmailStr
    password: str
    name: str

class SessionDataResponse(BaseModel):
    id: str
    email: str
    name: str
    picture: str
    session_token: str
