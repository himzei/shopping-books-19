"""협업 필터링 추천: "이 상품을 본 고객이 함께 산 상품".

사용자 기반 협업 필터링(User-based CF)을 상품 맥락에 적용한다.

1. 사용자-도서 상호작용 행렬
     조회 = log(1 + 조회수) · 장바구니 3 · 구매 5  (구매일수록 강한 선호)
2. 이웃 = 기준 도서를 조회·담기·구매한 다른 고객
3. 이웃 가중치 = 0.5 + 유사도 / 최대 유사도  (유사도 = 상호작용 벡터의 코사인 유사도)
     가장 비슷한 고객은 1.5, 전혀 다른 고객은 0.5 → 취향이 비슷한 고객의 구매를 최대 3배 반영하되
     한두 명의 구매가 다수의 구매를 뒤집지는 못하게 한다.
     로그인하지 않았거나 기록이 없으면 모든 이웃을 동일 가중치로 본다 (단순 동시구매).
4. 후보 점수 = Σ (이웃 가중치 × 그 이웃의 구매 여부) / √(후보의 전체 구매자 수)
     √ 보정으로 원래 잘 팔리는 책이 항상 상위에 오는 현상(인기 편향)을 줄인다.
5. 2명 이상이 산 책을 우선하고, 부족하면 1명이 산 책으로 채운다 (우연한 동시구매 노이즈 감소).
6. 기준 도서와 같은 책(제목이 같은 다른 판), 내가 이미 산 책은 제외한다.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Book, CartItem, ClickEvent, Order, OrderItem
from .content_rec import title_key

CART_WEIGHT, PURCHASE_WEIGHT = 3.0, 5.0
MIN_NEIGHBOR_WEIGHT = 0.5  # 취향이 전혀 다른 이웃의 가중치 (가장 비슷한 이웃은 1.5)
MIN_SUPPORT = 2  # 우선 노출할 최소 구매자 수

Vector = dict[str, float]


@dataclass
class AlsoBought:
    book: Book
    score: float
    buyers: int  # 기준 도서를 본 고객 중 이 책을 산 사람 수
    similar_buyers: int  # 그중 나와 취향이 비슷한(유사도 > 0) 사람 수


@dataclass
class AlsoBoughtResult:
    items: list[AlsoBought]
    viewers: int
    personalized: bool


def _interactions(db: Session, isbns: set[str] | None = None, users: set[int] | None = None):
    """(user_id, isbn) → 가중치, 그리고 구매 집합."""
    vec: dict[int, Vector] = defaultdict(lambda: defaultdict(float))
    bought: dict[int, set[str]] = defaultdict(set)

    q = select(ClickEvent.user_id, ClickEvent.isbn, func.count()).group_by(ClickEvent.user_id, ClickEvent.isbn)
    if users is not None:
        q = q.where(ClickEvent.user_id.in_(users))
    for uid, isbn, n in db.execute(q):
        vec[uid][isbn] += math.log1p(n)

    q = select(CartItem.user_id, CartItem.isbn)
    if users is not None:
        q = q.where(CartItem.user_id.in_(users))
    for uid, isbn in db.execute(q):
        vec[uid][isbn] += CART_WEIGHT

    q = select(Order.user_id, OrderItem.isbn).join(Order, Order.id == OrderItem.order_id).where(Order.status == "PAID")
    if users is not None:
        q = q.where(Order.user_id.in_(users))
    for uid, isbn in db.execute(q):
        if isbn not in bought[uid]:
            vec[uid][isbn] += PURCHASE_WEIGHT
            bought[uid].add(isbn)
    return vec, bought


def _cosine(a: Vector, b: Vector) -> float:
    if not a or not b:
        return 0.0
    if len(a) > len(b):
        a, b = b, a
    dot = sum(v * b.get(k, 0.0) for k, v in a.items())
    if dot == 0:
        return 0.0
    return dot / (math.sqrt(sum(v * v for v in a.values())) * math.sqrt(sum(v * v for v in b.values())))


def also_bought(db: Session, isbn: str, user_id: int | None, limit: int = 6) -> AlsoBoughtResult:
    # 1) 기준 도서와 상호작용한 고객(이웃)
    neighbors: set[int] = set(db.scalars(select(ClickEvent.user_id).where(ClickEvent.isbn == isbn)))
    neighbors |= set(db.scalars(select(CartItem.user_id).where(CartItem.isbn == isbn)))
    neighbors |= set(
        db.scalars(select(Order.user_id).join(OrderItem, Order.id == OrderItem.order_id).where(OrderItem.isbn == isbn))
    )
    if user_id is not None:
        neighbors.discard(user_id)
    if not neighbors:
        return AlsoBoughtResult(items=[], viewers=0, personalized=False)

    users = neighbors | ({user_id} if user_id is not None else set())
    vec, bought = _interactions(db, users=users)

    # 2) 이웃 가중치 = 나와의 취향 유사도
    me = vec.get(user_id, {}) if user_id is not None else {}
    personalized = bool(me)
    sims = {u: _cosine(me, vec.get(u, {})) for u in neighbors} if personalized else {u: 1.0 for u in neighbors}

    max_sim = max(sims.values(), default=0.0) or 1.0

    # 3) 이웃이 산 다른 책 집계
    score: dict[str, float] = defaultdict(float)
    buyers: dict[str, int] = defaultdict(int)
    similar: dict[str, int] = defaultdict(int)
    for u in neighbors:
        w = MIN_NEIGHBOR_WEIGHT + sims[u] / max_sim if personalized else 1.0
        for j in bought.get(u, ()):
            score[j] += w
            buyers[j] += 1
            if personalized and sims[u] > 0:
                similar[j] += 1

    exclude_titles = set()
    target = db.get(Book, isbn)
    if target is not None:
        exclude_titles.add(title_key(target.title))
    my_bought = bought.get(user_id, set()) if user_id is not None else set()
    candidates = [j for j in score if j != isbn and j not in my_bought]
    if not candidates:
        return AlsoBoughtResult(items=[], viewers=len(neighbors), personalized=personalized)

    # 4) 인기 편향 보정: 후보별 전체 구매자 수
    total_buyers = dict(
        db.execute(
            select(OrderItem.isbn, func.count(func.distinct(Order.user_id)))
            .join(Order, Order.id == OrderItem.order_id)
            .where(OrderItem.isbn.in_(candidates))
            .group_by(OrderItem.isbn)
        ).all()
    )
    books = {b.isbn: b for b in db.scalars(select(Book).where(Book.isbn.in_(candidates)))}

    ranked = sorted(
        candidates,
        key=lambda j: (buyers[j] >= MIN_SUPPORT, score[j] / math.sqrt(max(1, total_buyers.get(j, 1))), buyers[j]),
        reverse=True,
    )
    items: list[AlsoBought] = []
    for j in ranked:
        b = books.get(j)
        if b is None or title_key(b.title) in exclude_titles:
            continue
        exclude_titles.add(title_key(b.title))
        items.append(
            AlsoBought(
                book=b,
                score=round(score[j] / math.sqrt(max(1, total_buyers.get(j, 1))), 4),
                buyers=buyers[j],
                similar_buyers=similar[j],
            )
        )
        if len(items) >= limit:
            break
    return AlsoBoughtResult(items=items, viewers=len(neighbors), personalized=personalized)
