"""행동 기반 추천 ("AI추천").

1. 행동 점수 (사용자 u, 도서 i)
     클릭     : 상세 페이지에 들어온 적이 있으면       1.0
     조회수   : 다시 본 횟수 1회당 0.5               최대 3.0
     체류시간 : 누적 30초당 0.5                      최대 3.0
     장바구니 : 담겨 있으면                          3.0
     구매     : 구매했으면                            5.0
     × 시간 감쇠 0.5 ** (마지막 행동 후 경과일 / 21)   최근 행동일수록 크게
2. 아이템 기반 협업 필터링
     도서 i 의 벡터 = 모든 사용자의 행동 점수 열 → 도서 간 코사인 유사도
     공통 사용자 수가 적은 유사도는 n / (n + SHRINK) 로 줄인다 (우연한 일치 보정).
3. 추천 점수(j) = Σ_i 나의 행동 점수(i) × 유사도(i, j)
     구매·장바구니·조회한 책은 제외, 제목이 같은 다른 판도 제외.
4. 추천 이유 = 점수에 가장 크게 기여한 "내가 행동한 책" 과 그 책에서 가장 강했던 행동.
5. 로그인하지 않았거나 행동 기록이 없으면 전체 사용자의 행동 점수 합계 순 (인기 행동 순).

행렬은 행동 로그가 바뀌기 전까지 캐시한다.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Book, CartItem, ClickEvent, DwellEvent, Order, OrderItem
from .content_rec import title_key

W_CLICK = 1.0
W_REVIEW, MAX_REVIEW = 0.5, 3.0  # 재조회 1회당
W_DWELL_PER_30S, MAX_DWELL = 0.5, 3.0
W_CART = 3.0
W_PURCHASE = 5.0
HALF_LIFE_DAYS = 21.0
SHRINK = 3.0

SIGNAL_LABEL = {"purchase": "구매한", "cart": "장바구니에 담은", "dwell": "오래 본", "views": "여러 번 본", "click": "관심 있게 본"}


@dataclass
class Signals:
    clicks: int = 0  # 상세 진입 횟수
    dwell: int = 0  # 누적 체류(초)
    cart: bool = False
    purchase: bool = False
    last: datetime | None = None

    def parts(self) -> dict[str, float]:
        return {
            "click": W_CLICK if self.clicks else 0.0,
            "views": min(MAX_REVIEW, W_REVIEW * max(0, self.clicks - 1)),
            "dwell": min(MAX_DWELL, W_DWELL_PER_30S * self.dwell / 30),
            "cart": W_CART if self.cart else 0.0,
            "purchase": W_PURCHASE if self.purchase else 0.0,
        }

    def score(self, now: datetime) -> float:
        age = (now - self.last).total_seconds() / 86400 if self.last else 0.0
        return sum(self.parts().values()) * 0.5 ** (max(0.0, age) / HALF_LIFE_DAYS)

    def strongest(self) -> str:
        parts = self.parts()
        return max(parts, key=parts.get)


def _utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


@dataclass
class Matrix:
    signals: dict[int, dict[str, Signals]]  # user → isbn → 행동
    scores: dict[int, dict[str, float]]  # user → isbn → 행동 점수
    item_users: dict[str, dict[int, float]]  # isbn → user → 점수 (열 벡터)
    item_norm: dict[str, float]
    built_at: datetime


_cache: tuple[tuple, Matrix] | None = None


def _cache_key(db: Session) -> tuple:
    parts = []
    for model in (ClickEvent, DwellEvent, CartItem, OrderItem):
        parts.extend(db.execute(select(func.count(model.id), func.max(model.id))).one())
    parts.append(db.scalar(select(func.sum(CartItem.quantity))))
    return tuple(parts)


def build_matrix(db: Session) -> Matrix:
    global _cache
    key = _cache_key(db)
    if _cache and _cache[0] == key:
        return _cache[1]

    sig: dict[int, dict[str, Signals]] = defaultdict(lambda: defaultdict(Signals))

    def touch(uid: int, isbn: str, ts: datetime | None) -> Signals:
        s = sig[uid][isbn]
        if ts is not None:
            ts = _utc(ts)
            s.last = ts if s.last is None else max(s.last, ts)
        return s

    for uid, isbn, n, last in db.execute(
        select(ClickEvent.user_id, ClickEvent.isbn, func.count(), func.max(ClickEvent.created_at)).group_by(
            ClickEvent.user_id, ClickEvent.isbn
        )
    ):
        touch(uid, isbn, last).clicks += n
    for uid, isbn, secs, last in db.execute(
        select(DwellEvent.user_id, DwellEvent.isbn, func.sum(DwellEvent.seconds), func.max(DwellEvent.created_at)).group_by(
            DwellEvent.user_id, DwellEvent.isbn
        )
    ):
        touch(uid, isbn, last).dwell += int(secs or 0)
    for uid, isbn in db.execute(select(CartItem.user_id, CartItem.isbn)):
        touch(uid, isbn, None).cart = True
    for uid, isbn, ts in db.execute(
        select(Order.user_id, OrderItem.isbn, Order.created_at)
        .join(Order, Order.id == OrderItem.order_id)
        .where(Order.status == "PAID")
    ):
        touch(uid, isbn, ts).purchase = True

    now = datetime.now(timezone.utc)
    scores = {u: {i: s.score(now) for i, s in items.items()} for u, items in sig.items()}
    item_users: dict[str, dict[int, float]] = defaultdict(dict)
    for u, items in scores.items():
        for i, v in items.items():
            if v > 0:
                item_users[i][u] = v
    item_norm = {i: math.sqrt(sum(v * v for v in col.values())) for i, col in item_users.items()}

    m = Matrix(signals=sig, scores=scores, item_users=item_users, item_norm=item_norm, built_at=now)
    _cache = (key, m)
    return m


def _item_sim(m: Matrix, a: str, b: str) -> float:
    ca, cb = m.item_users.get(a), m.item_users.get(b)
    if not ca or not cb:
        return 0.0
    if len(ca) > len(cb):
        ca, cb = cb, ca
    common = [u for u in ca if u in cb]
    if not common:
        return 0.0
    dot = sum(ca[u] * cb[u] for u in common)
    return dot / (m.item_norm[a] * m.item_norm[b]) * (len(common) / (len(common) + SHRINK))


@dataclass
class AiItem:
    book: Book
    score: float
    reason_book: Book | None
    reason_signal: str | None


@dataclass
class AiResult:
    items: list[AiItem]
    personalized: bool
    summary: dict[str, int]  # 내 행동 요약


def recommend(db: Session, user_id: int | None, limit: int = 6) -> AiResult:
    m = build_matrix(db)
    books = {b.isbn: b for b in db.scalars(select(Book).where(Book.price > 0))}
    mine = m.scores.get(user_id, {}) if user_id is not None else {}
    my_sig = m.signals.get(user_id, {}) if user_id is not None else {}

    summary = {
        "clicks": sum(s.clicks for s in my_sig.values()),
        "books_viewed": sum(1 for s in my_sig.values() if s.clicks),
        "dwell_minutes": round(sum(s.dwell for s in my_sig.values()) / 60),
        "cart": sum(1 for s in my_sig.values() if s.cart),
        "purchase": sum(1 for s in my_sig.values() if s.purchase),
    }

    used_titles = {title_key(books[i].title) for i in mine if i in books}
    items: list[AiItem] = []

    if mine:
        # 내 행동 점수 상위 도서를 씨앗으로 (계산량 제한)
        seeds = sorted(mine.items(), key=lambda kv: kv[1], reverse=True)[:30]
        score: dict[str, float] = defaultdict(float)
        best: dict[str, tuple[float, str]] = {}
        for i, w in seeds:
            if i not in m.item_users:
                continue
            for j in books:
                if j in mine:
                    continue
                s = _item_sim(m, i, j)
                if s <= 0:
                    continue
                contrib = w * s
                score[j] += contrib
                if contrib > best.get(j, (0.0, ""))[0]:
                    best[j] = (contrib, i)
        for j in sorted(score, key=score.get, reverse=True):
            t = title_key(books[j].title)
            if t in used_titles:
                continue
            used_titles.add(t)
            src = best[j][1]
            items.append(
                AiItem(
                    book=books[j],
                    score=round(score[j], 4),
                    reason_book=books.get(src),
                    reason_signal=SIGNAL_LABEL[m.signals[user_id][src].strongest()],
                )
            )
            if len(items) >= limit:
                break

    # 부족하면 전체 사용자의 행동 점수 합계 순으로 채움
    if len(items) < limit:
        total: dict[str, float] = defaultdict(float)
        for col_isbn, col in m.item_users.items():
            total[col_isbn] = sum(col.values())
        for j in sorted(total, key=total.get, reverse=True):
            if j in mine or j not in books or any(x.book.isbn == j for x in items):
                continue
            t = title_key(books[j].title)
            if t in used_titles:
                continue
            used_titles.add(t)
            items.append(AiItem(book=books[j], score=round(total[j], 4), reason_book=None, reason_signal=None))
            if len(items) >= limit:
                break

    return AiResult(items=items, personalized=bool(mine), summary=summary)
