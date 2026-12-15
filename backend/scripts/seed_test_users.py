"""추천 알고리즘 개발용 테스트 데이터 생성 스크립트.

테스트 유저 100명과 그들의 클릭(상세 조회) 로그, 체류시간, 장바구니, 주문 데이터를 만든다.
무작위가 아니라 "패턴이 있는" 데이터를 만들어야 추천 알고리즘을 검증할 수 있으므로
다음 규칙으로 행동을 생성한다.

  * 도서 인기도: 파레토 분포 → 소수의 베스트셀러에 클릭/구매가 몰림 (인기도 기반 추천 검증)
  * 유저 취향: 유저마다 선호 분야 1~3개 → 클릭의 대부분이 선호 분야 (콘텐츠/협업 필터링 검증)
  * 함께 사는 책: 같은 분야 도서 쌍을 정해 두고 한쪽을 사면 높은 확률로 같이 구매 (연관 규칙 검증)
  * 퍼널: 클릭 → 장바구니 → 구매 순서로, 구매 시각은 해당 책을 처음 클릭한 이후

사용법 (backend 폴더에서):
    .venv\\Scripts\\python -m scripts.seed_test_users           # 생성 (이미 있으면 중단)
    .venv\\Scripts\\python -m scripts.seed_test_users --reset   # 기존 테스트 유저 삭제 후 재생성

테스트 계정: tester001@example.com ~ tester100@example.com / 비밀번호 test1234
"""

from __future__ import annotations

import argparse
import random
from collections import Counter
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.database import Base, SessionLocal, engine
from app.models import Book, CartItem, ClickEvent, Order, OrderItem, User
from app.security import hash_password
from app.services.sample_books import SAMPLE_BOOKS
from scripts.seed_dwell import seed_dwell

NUM_USERS = 100
PASSWORD = "test1234"
EMAIL_FMT = "tester{:03d}@example.com"
EMAIL_LIKE = "tester%@example.com"
DAYS = 90  # 최근 90일간의 행동으로 생성
SEED = 42  # 같은 데이터를 재현할 수 있도록 고정

SURNAMES = list("김이박최정강조윤장임한오서신권황안송류홍")
GIVEN = ["민준", "서연", "도윤", "지우", "하준", "서윤", "시우", "하은", "예준", "지민",
         "주원", "수아", "지호", "채원", "준서", "다은", "현우", "예린", "건우", "소율"]
CITIES = ["서울시 강남구", "서울시 마포구", "서울시 종로구", "부산시 해운대구", "대구시 수성구",
          "인천시 연수구", "광주시 서구", "대전시 유성구", "경기도 성남시", "경기도 수원시"]


def ensure_books(db) -> list[Book]:
    """DB에 캐시된 도서 + 내장 샘플 도서를 사용한다 (가격 0원 도서는 제외)."""
    for data in SAMPLE_BOOKS:
        if db.get(Book, data["isbn"]) is None:
            db.add(Book(**data))
    db.commit()
    books = db.scalars(select(Book).where(Book.price > 0)).all()
    if len(books) < 20:
        raise SystemExit(f"도서가 {len(books)}권뿐입니다. 서버에서 도서 목록을 몇 번 조회해 캐시를 채운 뒤 다시 실행하세요.")
    return list(books)


def delete_test_users(db) -> int:
    users = db.scalars(select(User).where(User.email.like(EMAIL_LIKE))).all()
    for u in users:
        db.delete(u)  # cart_items / orders / clicks 는 ORM cascade 로 함께 삭제
    db.commit()
    return len(users)


def weighted_sample(rng: random.Random, items: list, weights: list[float], k: int) -> list:
    """가중치 비복원 추출."""
    pool, w, picked = list(items), list(weights), []
    for _ in range(min(k, len(pool))):
        i = rng.choices(range(len(pool)), weights=w)[0]
        picked.append(pool.pop(i))
        w.pop(i)
    return picked


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--reset", action="store_true", help="기존 테스트 유저와 그 데이터를 지우고 다시 생성")
    args = parser.parse_args()

    Base.metadata.create_all(bind=engine)  # click_events 테이블 생성
    rng = random.Random(SEED)
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=DAYS)

    with SessionLocal() as db:
        existing = db.scalar(select(func.count()).select_from(User).where(User.email.like(EMAIL_LIKE)))
        if existing:
            if not args.reset:
                raise SystemExit(f"테스트 유저 {existing}명이 이미 있습니다. 다시 만들려면 --reset 을 붙이세요.")
            print(f"기존 테스트 유저 {delete_test_users(db)}명 삭제")

        books = ensure_books(db)
        by_cat: dict[str, list[Book]] = {}
        for b in books:
            by_cat.setdefault(b.category or "기타", []).append(b)
        categories = [c for c, bs in by_cat.items() if len(bs) >= 2]
        cat_size = {c: len(by_cat[c]) for c in categories}

        # 도서 인기도 (파레토 → 롱테일)
        popularity = {b.isbn: min(rng.paretovariate(2.0), 10.0) for b in books}

        # 함께 구매되는 도서 쌍 (같은 분야 안에서)
        bundles: dict[str, str] = {}
        for c in categories:
            bs = rng.sample(by_cat[c], len(by_cat[c]))
            for a, b in zip(bs[0:4:2], bs[1:4:2]):
                bundles[a.isbn], bundles[b.isbn] = b.isbn, a.isbn

        password_hash = hash_password(PASSWORD)  # 테스트 계정은 같은 해시를 공유 (생성 속도)
        stats = Counter()

        for n in range(1, NUM_USERS + 1):
            name = rng.choice(SURNAMES) + rng.choice(GIVEN)
            joined = start + timedelta(days=rng.uniform(0, DAYS * 0.3))
            user = User(email=EMAIL_FMT.format(n), name=name, password_hash=password_hash, created_at=joined)
            db.add(user)
            db.flush()

            # 선호 분야 (도서가 많은 분야일수록 선택되기 쉬움)
            favs = set(weighted_sample(rng, categories, [cat_size[c] for c in categories], rng.choice([1, 1, 2, 2, 3])))
            affinity = {b.isbn: popularity[b.isbn] * (6.0 if (b.category or "기타") in favs else 0.4) for b in books}
            activity = rng.lognormvariate(0, 0.6)  # 헤비 유저 / 라이트 유저

            # 1) 클릭: 같은 책을 여러 번 볼 수 있음
            n_clicks = max(5, min(150, int(25 * activity)))
            first_click: dict[str, datetime] = {}
            click_count: Counter[str] = Counter()
            isbns = list(affinity)
            weights = list(affinity.values())
            for _ in range(n_clicks):
                isbn = rng.choices(isbns, weights=weights)[0]
                ts = joined + (now - joined) * rng.random()
                db.add(ClickEvent(user_id=user.id, isbn=isbn, created_at=ts))
                click_count[isbn] += 1
                first_click[isbn] = min(first_click.get(isbn, ts), ts)
            stats["clicks"] += n_clicks

            clicked = list(click_count)
            # 많이 본 책일수록 구매 확률이 높음
            buy_weights = [click_count[i] ** 1.5 * popularity[i] for i in clicked]

            # 2) 구매: 0~5건, 주문당 1~3권
            purchased: set[str] = set()
            n_orders = rng.choices([0, 1, 2, 3, 4, 5], weights=[15, 30, 25, 15, 10, 5])[0]
            n_orders = min(n_orders, max(0, int(len(clicked) / 2)))
            candidates = [i for i in clicked]
            for _ in range(n_orders):
                pool = [i for i in candidates if i not in purchased]
                if not pool:
                    break
                picks = weighted_sample(rng, pool, [buy_weights[clicked.index(i)] for i in pool], rng.choice([1, 1, 2, 3]))
                for isbn in list(picks):  # 함께 사는 책
                    partner = bundles.get(isbn)
                    if partner and partner not in purchased and partner not in picks and rng.random() < 0.6:
                        picks.append(partner)
                        if partner not in first_click:  # 클릭 없이 구매하지 않도록 클릭도 남김
                            ts = first_click[isbn] - timedelta(minutes=rng.randint(1, 60))
                            db.add(ClickEvent(user_id=user.id, isbn=partner, created_at=ts))
                            first_click[partner] = ts
                            stats["clicks"] += 1
                # 구매 시각: 담긴 책들을 모두 클릭한 뒤
                after = max(first_click[i] for i in picks)
                ordered_at = min(now, after + timedelta(hours=rng.uniform(0.2, 72)))
                items = []
                for isbn in picks:
                    b = db.get(Book, isbn)
                    qty = 1 if rng.random() < 0.9 else 2
                    items.append(OrderItem(isbn=isbn, title=b.title, cover_url=b.cover_url, unit_price=b.price, quantity=qty))
                    purchased.add(isbn)
                db.add(Order(
                    user_id=user.id,
                    total_price=sum(i.unit_price * i.quantity for i in items),
                    status="PAID",
                    recipient=name,
                    phone=f"010-{rng.randint(1000, 9999)}-{rng.randint(1000, 9999)}",
                    address=f"{rng.choice(CITIES)} 테스트로 {rng.randint(1, 300)}",
                    created_at=ordered_at,
                    items=items,
                ))
                stats["orders"] += 1
                stats["order_items"] += len(items)

            # 3) 장바구니: 클릭했지만 아직 사지 않은 책 0~4권
            pool = [i for i in clicked if i not in purchased]
            n_cart = min(len(pool), rng.choices([0, 1, 2, 3, 4], weights=[30, 30, 20, 12, 8])[0])
            for isbn in weighted_sample(rng, pool, [buy_weights[clicked.index(i)] for i in pool], n_cart):
                db.add(CartItem(user_id=user.id, isbn=isbn, quantity=1 if rng.random() < 0.85 else 2))
                stats["cart_items"] += 1

            stats["users"] += 1

        db.commit()
        stats["dwells"] = seed_dwell(db)  # 클릭마다 체류시간

    print(
        f"완료: 유저 {stats['users']}명 · 클릭 {stats['clicks']}건 · 장바구니 {stats['cart_items']}건 · "
        f"주문 {stats['orders']}건(도서 {stats['order_items']}권) · 체류시간 {stats['dwells']}건 · 대상 도서 {len(books)}권"
    )
    print(f"로그인: {EMAIL_FMT.format(1)} ~ {EMAIL_FMT.format(NUM_USERS)} / {PASSWORD}")


if __name__ == "__main__":
    main()
