from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Book, CartItem, User
from ..schemas import CartAdd, CartOut, CartUpdate
from ..security import get_current_user
from ..services.book_api import book_api
from .books import upsert_book

router = APIRouter(prefix="/api/cart", tags=["cart"])


def build_cart(db: Session, user: User) -> CartOut:
    items = db.scalars(select(CartItem).where(CartItem.user_id == user.id).order_by(CartItem.id)).all()
    return CartOut(
        items=items,
        total_price=sum(i.book.price * i.quantity for i in items),
        total_quantity=sum(i.quantity for i in items),
    )


def _get_own_item(db: Session, user: User, item_id: int) -> CartItem:
    item = db.get(CartItem, item_id)
    if item is None or item.user_id != user.id:
        raise HTTPException(status_code=404, detail="장바구니 항목을 찾을 수 없습니다.")
    return item


@router.get("", response_model=CartOut)
def get_cart(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return build_cart(db, user)


@router.post("", response_model=CartOut, status_code=status.HTTP_201_CREATED)
async def add_to_cart(body: CartAdd, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if db.get(Book, body.isbn) is None:
        data = await book_api.get_by_isbn(body.isbn)
        if data is None:
            raise HTTPException(status_code=404, detail="도서를 찾을 수 없습니다.")
        upsert_book(db, data)
    item = db.scalar(select(CartItem).where(CartItem.user_id == user.id, CartItem.isbn == body.isbn))
    if item:
        item.quantity = min(item.quantity + body.quantity, 99)
    else:
        db.add(CartItem(user_id=user.id, isbn=body.isbn, quantity=body.quantity))
    db.commit()
    return build_cart(db, user)


@router.patch("/{item_id}", response_model=CartOut)
def update_cart_item(
    item_id: int, body: CartUpdate, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    _get_own_item(db, user, item_id).quantity = body.quantity
    db.commit()
    return build_cart(db, user)


@router.delete("/{item_id}", response_model=CartOut)
def remove_cart_item(item_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    db.delete(_get_own_item(db, user, item_id))
    db.commit()
    return build_cart(db, user)
