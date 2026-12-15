from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Book
from ..schemas import BookOut, BookPage
from ..services.book_api import book_api

router = APIRouter(prefix="/api/books", tags=["books"])


def upsert_book(db: Session, data: dict) -> Book:
    book = db.get(Book, data["isbn"])
    if book is None:
        book = Book(**data)
        db.add(book)
    else:
        for key, value in data.items():
            setattr(book, key, value)
    return book


@router.get("", response_model=BookPage)
async def search_books(
    q: str = Query("", max_length=100, description="도서명/저자 검색어"),
    page: int = Query(1, ge=1),
    size: int = Query(12, ge=1, le=50),
    db: Session = Depends(get_db),
):
    books, total, source = await book_api.search(q, page, size)
    for b in books:
        upsert_book(db, b)
    db.commit()
    return BookPage(items=[BookOut(**b) for b in books], total=total, page=page, size=size, source=source)


@router.get("/{isbn}", response_model=BookOut)
async def get_book(isbn: str, db: Session = Depends(get_db)):
    cached = db.get(Book, isbn)
    if cached is not None:
        return cached
    data = await book_api.get_by_isbn(isbn)
    if data is None:
        raise HTTPException(status_code=404, detail="도서를 찾을 수 없습니다.")
    book = upsert_book(db, data)
    db.commit()
    return book
