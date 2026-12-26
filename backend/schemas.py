from __future__ import annotations

from pydantic import BaseModel, Field


class RegisterRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=50)
    password: str = Field(..., min_length=4, max_length=128)
    nickname: str = Field(..., min_length=1, max_length=50)
    bio: str = Field(default="", max_length=500)


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=50)
    password: str = Field(..., min_length=1, max_length=128)


class StatusUpdateRequest(BaseModel):
    status: str = Field(..., description="wish | doing | done")


class ReviewCreateRequest(BaseModel):
    rating: int = Field(..., ge=1, le=5)
    content: str = Field(default="", max_length=2000)


class ReviewUpdateRequest(BaseModel):
    rating: int = Field(..., ge=1, le=5)
    content: str = Field(default="", max_length=2000)


class DoulistCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=100)
    description: str = Field(default="", max_length=1000)


class DoulistItemAddRequest(BaseModel):
    work_id: int = Field(..., ge=1)
    recommendation: str = Field(default="", max_length=500)
