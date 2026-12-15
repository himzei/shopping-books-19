"""연관 규칙(Association Rules): 주문 내역에서 함께 구매되는 조합 찾기.

거래(transaction) = 결제 완료된 주문 1건에 담긴 도서 집합.

1. Apriori 로 빈발 항목집합(frequent itemset)을 찾는다.
     - 1권짜리부터 시작해 k권 빈발 집합끼리 합쳐 k+1권 후보를 만들고,
       부분집합 중 하나라도 빈발하지 않으면 후보에서 제외(Apriori 성질)한 뒤 실제 등장 횟수를 센다.
     - 최소 지지 횟수 MIN_SUPPORT_COUNT 이상, 최대 MAX_LEN 권까지.
2. 기준 도서 X 에 대해 규칙 X → Y 를 만든다.
     support    = P(X ∧ Y)          전체 주문 중 둘이 함께 담긴 비율
     confidence = P(Y | X)          X 를 산 주문 중 Y 도 산 비율
     lift       = confidence / P(Y)  우연보다 몇 배 자주 함께 사는가 (> 1 이어야 의미 있는 연관)
3. lift > 1 인 규칙만 confidence → lift 순으로 정렬한다.
4. X 를 포함하는 가장 큰 빈발 집합을 "자주 함께 구매된 세트"로 함께 돌려준다.

마이닝 결과는 주문 데이터가 바뀌기 전까지 캐시한다.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from itertools import combinations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Book, Order, OrderItem
from .content_rec import title_key

MIN_SUPPORT_COUNT = 2  # 최소 2건의 주문에서 함께 등장
MAX_LEN = 3  # 최대 3권 조합까지 탐색
MIN_LIFT = 1.0

Itemset = frozenset[str]


@dataclass
class Mined:
    n_transactions: int
    counts: dict[Itemset, int]  # 빈발 항목집합 → 등장 주문 수


def _transactions(db: Session) -> list[set[str]]:
    baskets: dict[int, set[str]] = {}
    rows = db.execute(
        select(OrderItem.order_id, OrderItem.isbn)
        .join(Order, Order.id == OrderItem.order_id)
        .where(Order.status == "PAID")
    )
    for oid, isbn in rows:
        baskets.setdefault(oid, set()).add(isbn)
    return list(baskets.values())


def apriori(transactions: list[set[str]], min_count: int = MIN_SUPPORT_COUNT, max_len: int = MAX_LEN) -> dict[Itemset, int]:
    counts: dict[Itemset, int] = {}

    # L1: 빈발 1-항목집합
    c1 = Counter(item for t in transactions for item in t)
    level = {frozenset([i]): n for i, n in c1.items() if n >= min_count}
    counts.update(level)

    k = 2
    while level and k <= max_len:
        prev = list(level)
        # 후보 생성: (k-1) 집합 두 개를 합쳐 k 집합
        candidates = {a | b for i, a in enumerate(prev) for b in prev[i + 1 :] if len(a | b) == k}
        # 가지치기: 모든 (k-1) 부분집합이 빈발해야 함
        candidates = {c for c in candidates if all(frozenset(s) in level for s in combinations(c, k - 1))}
        if not candidates:
            break
        # 등장 횟수 세기 (2개 이상 담긴 주문만 의미 있음)
        cnt: Counter = Counter()
        for t in transactions:
            if len(t) < k:
                continue
            for c in candidates:
                if c <= t:
                    cnt[c] += 1
        level = {c: n for c, n in cnt.items() if n >= min_count}
        counts.update(level)
        k += 1
    return counts


_cache: tuple[tuple, Mined] | None = None


def mine(db: Session) -> Mined:
    global _cache
    key = tuple(db.execute(select(func.count(OrderItem.id), func.max(OrderItem.id))).one())
    if _cache and _cache[0] == key:
        return _cache[1]
    transactions = _transactions(db)
    mined = Mined(n_transactions=len(transactions), counts=apriori(transactions))
    _cache = (key, mined)
    return mined


@dataclass
class Rule:
    book: Book
    count: int  # X 와 Y 가 함께 담긴 주문 수
    support: float
    confidence: float
    lift: float


@dataclass
class BundleResult:
    rules: list[Rule]
    base_count: int  # X 가 담긴 주문 수
    transactions: int
    best_set: list[Book]  # X 를 포함하는 가장 큰 빈발 집합 (X 제외)
    best_set_count: int


def rules_for(db: Session, isbn: str, limit: int = 4) -> BundleResult:
    mined = mine(db)
    n = mined.n_transactions
    x = frozenset([isbn])
    n_x = mined.counts.get(x, 0)
    if not n or not n_x:
        return BundleResult(rules=[], base_count=n_x, transactions=n, best_set=[], best_set_count=0)

    base = db.get(Book, isbn)
    base_title = title_key(base.title) if base else ""

    raw = []
    for itemset, n_xy in mined.counts.items():
        if len(itemset) != 2 or isbn not in itemset:
            continue
        (y,) = itemset - x
        n_y = mined.counts[frozenset([y])]
        confidence = n_xy / n_x
        lift = confidence / (n_y / n)
        if lift > MIN_LIFT:
            raw.append((confidence, lift, n_xy, y))
    raw.sort(reverse=True)

    books = {b.isbn: b for b in db.scalars(select(Book).where(Book.isbn.in_([r[3] for r in raw])))}
    rules: list[Rule] = []
    for confidence, lift, n_xy, y in raw:
        b = books.get(y)
        if b is None or title_key(b.title) == base_title:  # 같은 책의 다른 판은 조합으로 보지 않음
            continue
        rules.append(Rule(book=b, count=n_xy, support=n_xy / n, confidence=confidence, lift=lift))
        if len(rules) >= limit:
            break

    # X 를 포함하는 가장 큰(같으면 더 자주 등장한) 빈발 집합
    sets = [(len(s), c, s) for s, c in mined.counts.items() if isbn in s and len(s) >= 2]
    best_set: list[Book] = []
    best_count = 0
    if sets:
        _, best_count, s = max(sets, key=lambda t: (t[0], t[1]))
        others = [i for i in s if i != isbn]
        found = {b.isbn: b for b in db.scalars(select(Book).where(Book.isbn.in_(others)))}
        best_set = [found[i] for i in others if i in found and title_key(found[i].title) != base_title]

    return BundleResult(
        rules=rules, base_count=n_x, transactions=n, best_set=best_set, best_set_count=best_count if best_set else 0
    )
