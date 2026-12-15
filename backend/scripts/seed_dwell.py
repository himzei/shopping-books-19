"""테스트 유저의 클릭 로그마다 체류시간(dwell_events)을 생성한다.

기존 클릭/장바구니/구매 데이터는 바꾸지 않고, 그 행동과 일관되게 체류시간만 덧붙인다.
  * 기본 체류시간: 로그정규분포 (중앙값 약 20초)
  * 나중에 구매한 책 ×3, 장바구니에 담은 책 ×2, 가장 많이 본 분야의 책 ×1.5
  → "오래 본 책일수록 관심이 크다" 는 신호가 데이터에 담긴다.

사용법 (backend 폴더에서):
    .venv\\Scripts\\python -m scripts.seed_dwell      # 테스트 유저의 체류시간을 지우고 다시 생성
"""

from __future__ import annotations

import random
from collections import Counter, defaultdict
from datetime import timedelta

from sqlalchemy import delete, select

from app.database import Base, SessionLocal, engine
from app.models import Book, CartItem, ClickEvent, DwellEvent, Order, OrderItem, User

EMAIL_LIKE = "tester%@example.com"
SEED = 7
MAX_SECONDS = 1800


def seed_dwell(db) -> int:
    rng = random.Random(SEED)
    user_ids = list(db.scalars(select(User.id).where(User.email.like(EMAIL_LIKE)).order_by(User.id)))
    if not user_ids:
        return 0
    db.execute(delete(DwellEvent).where(DwellEvent.user_id.in_(user_ids)))

    category = dict(db.execute(select(Book.isbn, Book.category)).all())
    bought = defaultdict(set)
    for uid, isbn in db.execute(
        select(Order.user_id, OrderItem.isbn).join(Order, Order.id == OrderItem.order_id).where(Order.user_id.in_(user_ids))
    ):
        bought[uid].add(isbn)
    carted = defaultdict(set)
    for uid, isbn in db.execute(select(CartItem.user_id, CartItem.isbn).where(CartItem.user_id.in_(user_ids))):
        carted[uid].add(isbn)

    clicks = defaultdict(list)
    for cid, uid, isbn, ts in db.execute(
        select(ClickEvent.id, ClickEvent.user_id, ClickEvent.isbn, ClickEvent.created_at)
        .where(ClickEvent.user_id.in_(user_ids))
        .order_by(ClickEvent.id)
    ):
        clicks[uid].append((isbn, ts))

    n = 0
    for uid in user_ids:
        fav = Counter(category.get(i, "") for i, _ in clicks[uid]).most_common(1)
        fav_cat = fav[0][0] if fav else None
        for isbn, ts in clicks[uid]:
            seconds = rng.lognormvariate(3.0, 0.8)  # 중앙값 e^3 ≈ 20초
            if isbn in bought[uid]:
                seconds *= 3
            elif isbn in carted[uid]:
                seconds *= 2
            if category.get(isbn) == fav_cat:
                seconds *= 1.5
            seconds = max(2, min(MAX_SECONDS, int(seconds)))
            db.add(DwellEvent(user_id=uid, isbn=isbn, seconds=seconds, created_at=ts + timedelta(seconds=seconds)))
            n += 1
    db.commit()
    return n


def main() -> None:
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        n = seed_dwell(db)
    print(f"체류시간 {n}건 생성")


if __name__ == "__main__":
    main()
