from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Book, ClickEvent, DwellEvent, User
from ..security import get_current_user

router = APIRouter(prefix="/api/events", tags=["events"])


class ClickIn(BaseModel):
    isbn: str = Field(min_length=1, max_length=20)


@router.post("/click", status_code=status.HTTP_204_NO_CONTENT)
def record_click(body: ClickIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """로그인 사용자의 도서 상세 조회를 기록한다."""
    if db.get(Book, body.isbn) is None:
        raise HTTPException(status_code=404, detail="도서를 찾을 수 없습니다.")
    db.add(ClickEvent(user_id=user.id, isbn=body.isbn))
    db.commit()


MAX_DWELL_SECONDS = 1800  # 탭을 켜 둔 채 자리를 비운 경우 등 과도한 값 제한


class DwellIn(BaseModel):
    isbn: str = Field(min_length=1, max_length=20)
    seconds: int = Field(ge=1, le=24 * 3600)


@router.post("/dwell", status_code=status.HTTP_204_NO_CONTENT)
def record_dwell(body: DwellIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """도서 상세 페이지 체류시간 기록 (페이지를 떠날 때 전송)."""
    if db.get(Book, body.isbn) is None:
        raise HTTPException(status_code=404, detail="도서를 찾을 수 없습니다.")
    db.add(DwellEvent(user_id=user.id, isbn=body.isbn, seconds=min(body.seconds, MAX_DWELL_SECONDS)))
    db.commit()
