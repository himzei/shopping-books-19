"""인기도 기반 추천.

기간(days) 안의 판매·조회 로그를 집계해 많이 팔리거나 많이 조회된 도서를 추천한다.

  sales  : 판매 수량 순 (동점이면 조회수)
  views  : 조회(클릭) 수 순 (동점이면 판매량)
  score  : 종합 인기 점수 순
           score = Σ (판매 수량 × SALE_WEIGHT + 조회 1회 × VIEW_WEIGHT) × 시간 감쇠
           시간 감쇠 = 0.5 ** (경과일 / HALF_LIFE_DAYS) → 최근 활동일수록 높게 반영
"""

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Book, ClickEvent, Order, OrderItem, User
from ..schemas import BookOut
from ..security import get_current_user, get_optional_user
from ..services.assoc_rules import rules_for
from ..services.behavior_rec import recommend as behavior_recommend
from ..services.collab_rec import also_bought
from ..services.content_rec import recommend_for_user

router = APIRouter(prefix="/api/recommendations", tags=["recommendations"])

SALE_WEIGHT = 5.0  # 구매는 클릭보다 강한 선호 신호
VIEW_WEIGHT = 1.0
HALF_LIFE_DAYS = 14.0


class PopularItem(BaseModel):
    rank: int
    book: BookOut
    sales: int
    views: int
    score: float


class PopularOut(BaseModel):
    sort: str
    days: int
    items: list[PopularItem]


def _as_utc(dt: datetime) -> datetime:
    # SQLite는 타임존 정보를 저장하지 않으므로 naive 값은 UTC로 간주
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


@router.get("/popular", response_model=PopularOut)
def popular_books(
    sort: Literal["score", "sales", "views"] = Query("score", description="정렬 기준"),
    days: int = Query(30, ge=1, le=365, description="집계 기간(일)"),
    limit: int = Query(10, ge=1, le=50),
    category: str = Query("", max_length=100, description="분류 필터 (비우면 전체)"),
    db: Session = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    since = now - timedelta(days=days)

    def decay(ts: datetime) -> float:
        age_days = max(0.0, (now - _as_utc(ts)).total_seconds() / 86400)
        return 0.5 ** (age_days / HALF_LIFE_DAYS)

    sales: dict[str, int] = defaultdict(int)
    views: dict[str, int] = defaultdict(int)
    score: dict[str, float] = defaultdict(float)

    sold_rows = db.execute(
        select(OrderItem.isbn, OrderItem.quantity, Order.created_at)
        .join(Order, Order.id == OrderItem.order_id)
        .where(Order.status == "PAID", Order.created_at >= since)
    )
    for isbn, qty, ts in sold_rows:
        sales[isbn] += qty
        score[isbn] += qty * SALE_WEIGHT * decay(ts)

    click_rows = db.execute(select(ClickEvent.isbn, ClickEvent.created_at).where(ClickEvent.created_at >= since))
    for isbn, ts in click_rows:
        views[isbn] += 1
        score[isbn] += VIEW_WEIGHT * decay(ts)

    if not score:
        return PopularOut(sort=sort, days=days, items=[])

    books = {b.isbn: b for b in db.scalars(select(Book).where(Book.isbn.in_(score.keys())))}
    if category:
        books = {k: b for k, b in books.items() if b.category == category}

    sort_key = {
        "score": lambda i: (score[i], sales[i], views[i]),
        "sales": lambda i: (sales[i], views[i], score[i]),
        "views": lambda i: (views[i], sales[i], score[i]),
    }[sort]
    ranked = sorted(
        (i for i in books if (sales[i] if sort == "sales" else views[i] if sort == "views" else score[i]) > 0),
        key=sort_key,
        reverse=True,
    )[:limit]

    return PopularOut(
        sort=sort,
        days=days,
        items=[
            PopularItem(
                rank=n,
                book=BookOut.model_validate(books[i]),
                sales=sales[i],
                views=views[i],
                score=round(score[i], 2),
            )
            for n, i in enumerate(ranked, 1)
        ],
    )


class ContentItem(BaseModel):
    book: BookOut
    score: float
    because: BookOut  # 추천 근거가 된, 사용자가 본 책
    matched: list[str]  # 공통 속성 (같은 분야, 같은 저자 ...)


class ContentOut(BaseModel):
    items: list[ContentItem]
    recent: list[BookOut]
    top_categories: list[str]


@router.get("/content", response_model=ContentOut)
def content_based(
    limit: int = Query(12, ge=1, le=50),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """로그인 사용자가 본·담은·산 책과 속성이 비슷한 책 추천 (콘텐츠 기반 필터링)."""
    result = recommend_for_user(db, user.id, limit)
    return ContentOut(
        items=[
            ContentItem(
                book=BookOut.model_validate(r.book),
                score=round(r.score, 4),
                because=BookOut.model_validate(r.because),
                matched=r.matched,
            )
            for r in result.items
        ],
        recent=[BookOut.model_validate(b) for b in result.recent],
        top_categories=result.top_categories,
    )


class AlsoBoughtItem(BaseModel):
    book: BookOut
    score: float
    buyers: int
    similar_buyers: int


class AlsoBoughtOut(BaseModel):
    items: list[AlsoBoughtItem]
    viewers: int
    personalized: bool


@router.get("/also-bought/{isbn}", response_model=AlsoBoughtOut)
def also_bought_books(
    isbn: str,
    limit: int = Query(6, ge=1, le=30),
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    """이 상품을 본 고객이 함께 산 상품 (사용자 기반 협업 필터링, 로그인 시 취향 유사도로 가중)."""
    result = also_bought(db, isbn, user.id if user else None, limit)
    return AlsoBoughtOut(
        items=[
            AlsoBoughtItem(
                book=BookOut.model_validate(i.book), score=i.score, buyers=i.buyers, similar_buyers=i.similar_buyers
            )
            for i in result.items
        ],
        viewers=result.viewers,
        personalized=result.personalized,
    )


class BundleRule(BaseModel):
    book: BookOut
    count: int
    support: float
    confidence: float
    lift: float


class BundleOut(BaseModel):
    rules: list[BundleRule]
    base_count: int
    transactions: int
    best_set: list[BookOut]
    best_set_count: int


@router.get("/bundles/{isbn}", response_model=BundleOut)
def bundles(isbn: str, limit: int = Query(4, ge=1, le=20), db: Session = Depends(get_db)):
    """연관 규칙: 주문 내역에서 이 책과 함께 구매되는 조합 (Apriori, support/confidence/lift)."""
    r = rules_for(db, isbn, limit)
    return BundleOut(
        rules=[
            BundleRule(
                book=BookOut.model_validate(x.book),
                count=x.count,
                support=round(x.support, 4),
                confidence=round(x.confidence, 4),
                lift=round(x.lift, 2),
            )
            for x in r.rules
        ],
        base_count=r.base_count,
        transactions=r.transactions,
        best_set=[BookOut.model_validate(b) for b in r.best_set],
        best_set_count=r.best_set_count,
    )


class AiItemOut(BaseModel):
    book: BookOut
    score: float
    reason_book: BookOut | None  # 추천 근거가 된, 내가 행동한 책
    reason_signal: str | None  # 그 책에서 가장 강했던 행동 (구매한, 오래 본 ...)


class AiOut(BaseModel):
    items: list[AiItemOut]
    personalized: bool
    summary: dict[str, int]


@router.get("/ai", response_model=AiOut)
def ai_recommend(
    limit: int = Query(6, ge=1, le=30),
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    """행동 기반 추천: 클릭·조회수·체류시간·장바구니·구매 가중 점수 + 아이템 기반 협업 필터링."""
    r = behavior_recommend(db, user.id if user else None, limit)
    return AiOut(
        items=[
            AiItemOut(
                book=BookOut.model_validate(i.book),
                score=i.score,
                reason_book=BookOut.model_validate(i.reason_book) if i.reason_book else None,
                reason_signal=i.reason_signal,
            )
            for i in r.items
        ],
        personalized=r.personalized,
        summary=r.summary,
    )
