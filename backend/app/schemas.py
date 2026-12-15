from datetime import datetime, timezone

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class BookOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    isbn: str
    title: str
    author: str = ""
    publisher: str = ""
    price: int = 0
    cover_url: str = ""
    description: str = ""
    published_date: str = ""
    category: str = ""


class BookPage(BaseModel):
    items: list[BookOut]
    total: int
    page: int
    size: int
    source: str  # "api" | "sample"


class UserCreate(BaseModel):
    email: EmailStr
    name: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=6, max_length=100)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    name: str


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class CartAdd(BaseModel):
    isbn: str
    quantity: int = Field(default=1, ge=1, le=99)


class CartUpdate(BaseModel):
    quantity: int = Field(ge=1, le=99)


class CartItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    quantity: int
    book: BookOut


class CartOut(BaseModel):
    items: list[CartItemOut]
    total_price: int
    total_quantity: int


class OrderCreate(BaseModel):
    recipient: str = Field(min_length=1, max_length=100)
    phone: str = Field(min_length=1, max_length=30)
    address: str = Field(min_length=1, max_length=500)


class OrderItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    isbn: str
    title: str
    cover_url: str
    unit_price: int
    quantity: int


class OrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    total_price: int
    status: str
    recipient: str
    phone: str
    address: str
    created_at: datetime
    items: list[OrderItemOut]

    @field_validator("created_at")
    @classmethod
    def _assume_utc(cls, v: datetime) -> datetime:
        # SQLite는 타임존을 저장하지 않으므로 UTC로 간주
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
