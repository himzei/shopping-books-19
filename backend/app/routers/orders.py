from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import CartItem, Order, OrderItem, User
from ..schemas import OrderCreate, OrderOut
from ..security import get_current_user

router = APIRouter(prefix="/api/orders", tags=["orders"])


@router.post("", response_model=OrderOut, status_code=status.HTTP_201_CREATED)
def create_order(body: OrderCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """장바구니 전체를 주문으로 전환 (결제는 모의 처리)."""
    cart = db.scalars(select(CartItem).where(CartItem.user_id == user.id)).all()
    if not cart:
        raise HTTPException(status_code=400, detail="장바구니가 비어 있습니다.")

    order = Order(
        user_id=user.id,
        recipient=body.recipient,
        phone=body.phone,
        address=body.address,
        total_price=sum(c.book.price * c.quantity for c in cart),
        items=[
            OrderItem(
                isbn=c.isbn,
                title=c.book.title,
                cover_url=c.book.cover_url,
                unit_price=c.book.price,
                quantity=c.quantity,
            )
            for c in cart
        ],
    )
    db.add(order)
    for c in cart:
        db.delete(c)
    db.commit()
    db.refresh(order)
    return order


@router.get("", response_model=list[OrderOut])
def list_orders(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return db.scalars(select(Order).where(Order.user_id == user.id).order_by(Order.id.desc())).all()


@router.get("/{order_id}", response_model=OrderOut)
def get_order(order_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    order = db.get(Order, order_id)
    if order is None or order.user_id != user.id:
        raise HTTPException(status_code=404, detail="주문을 찾을 수 없습니다.")
    return order
