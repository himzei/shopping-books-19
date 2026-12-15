"""콘텐츠 기반 추천.

1. 도서 속성 → 특징(feature) 추출
     분류 · 저자 · 출판사 · 제목(단어 + 글자 바이그램) · 소개글(단어) · 가격대
2. 특징마다 TF-IDF × 필드 가중치로 도서 벡터를 만들고 L2 정규화
     흔한 특징(예: 많은 책이 공유하는 분류)은 IDF 로 영향이 줄고, 드문 특징(같은 저자)은 커진다.
3. 사용자 프로필 = 사용자가 상호작용한 도서 벡터의 가중합
     조회 1회 1점(최근일수록 큼, 반감기 30일) · 장바구니 3점 · 구매 5점
4. 후보 도서 점수 = cos(프로필, 도서 벡터). 이미 보거나 담거나 산 책은 제외.
5. 이미 본 책과 제목이 같은 다른 판은 제외하고, 같은 저자는 최대 2권까지 (다양성)
6. 추천 이유 = 후보와 가장 비슷한 "사용자가 본 책" 과 공통 속성

외부 라이브러리 없이 순수 파이썬으로 계산한다 (도서 수천 권 수준까지 충분).
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Book, CartItem, ClickEvent, Order, OrderItem

FIELD_WEIGHTS = {
    "cat": 3.0,  # 분류
    "author": 2.5,  # 저자
    "pub": 1.0,  # 출판사
    "tw": 1.5,  # 제목 단어
    "tg": 1.0,  # 제목 글자 바이그램
    "dw": 0.5,  # 소개글 단어
    "price": 0.5,  # 가격대
}
CLICK_WEIGHT, CART_WEIGHT, PURCHASE_WEIGHT = 1.0, 3.0, 5.0
CLICK_HALF_LIFE_DAYS = 30.0
MAX_PER_AUTHOR = 2  # 같은 저자(시리즈)가 결과를 독차지하지 않도록

_ROLE = re.compile(r"^[^:：]{0,12}[:：]\s*")  # "저자 : ", "엮은이:" 등
_ROLE_SUFFIX = re.compile(r"\s*(저|지음|글|그림|옮김|역|엮음|편|편저|공저|외)\s*$")
_PAREN = re.compile(r"\([^)]*\)|\[[^\]]*\]|㈜")
_WORD = re.compile(r"[0-9A-Za-z가-힣]+")
_STOP = {"the", "and", "of", "편", "권", "제", "및", "the", "a", "an", "개정판", "시리즈"}


def split_authors(raw: str) -> list[str]:
    names = []
    for part in re.split(r"[;,·/]", raw or ""):
        name = _ROLE_SUFFIX.sub("", _ROLE.sub("", part.strip())).strip()
        if name:
            names.append(name)
    return names


def norm_publisher(raw: str) -> str:
    return _PAREN.sub("", raw or "").replace("주식회사", "").replace("도서출판", "").strip()


def words(text: str) -> list[str]:
    return [w.lower() for w in _WORD.findall(text or "") if len(w) >= 2 and w.lower() not in _STOP]


def bigrams(text: str) -> list[str]:
    s = "".join(_WORD.findall((text or "").lower()))
    return [s[i : i + 2] for i in range(len(s) - 1)]


def price_band(price: int) -> str:
    return "~1만" if price < 10000 else "1~2만" if price < 20000 else "2~3만" if price < 30000 else "3만~"


def title_key(title: str) -> str:
    """판(ISBN)만 다른 같은 책을 묶기 위한 정규화 제목."""
    return "".join(_WORD.findall((title or "").lower()))


def raw_features(b: Book) -> dict[str, Counter]:
    title = _PAREN.sub(" ", b.title or "")
    return {
        "cat": Counter([b.category] if b.category else []),
        "author": Counter(split_authors(b.author)),
        "pub": Counter([p] if (p := norm_publisher(b.publisher)) else []),
        "tw": Counter(words(title)),
        "tg": Counter(bigrams(title)),
        "dw": Counter(words(b.description)),
        "price": Counter([price_band(b.price)] if b.price else []),
    }


Vector = dict[str, float]


def cosine(a: Vector, b: Vector) -> float:
    if len(a) > len(b):
        a, b = b, a
    return sum(v * b.get(k, 0.0) for k, v in a.items())


@dataclass
class ItemIndex:
    books: dict[str, Book]
    vectors: dict[str, Vector]
    features: dict[str, dict[str, Counter]] = field(repr=False)


_cache: tuple[tuple, ItemIndex] | None = None


def build_index(db: Session) -> ItemIndex:
    """전체 도서의 TF-IDF 벡터. 도서 테이블이 바뀌지 않았으면 캐시를 재사용한다."""
    global _cache
    key = tuple(db.execute(select(func.count(Book.isbn), func.max(Book.updated_at))).one())
    if _cache and _cache[0] == key:
        return _cache[1]

    books = {b.isbn: b for b in db.scalars(select(Book).where(Book.price > 0))}
    feats = {isbn: raw_features(b) for isbn, b in books.items()}

    df: Counter = Counter()
    for f in feats.values():
        for fld, cnt in f.items():
            df.update(f"{fld}:{t}" for t in cnt)
    n = max(1, len(books))

    vectors: dict[str, Vector] = {}
    for isbn, f in feats.items():
        vec: Vector = {}
        for fld, cnt in f.items():
            for term, tf in cnt.items():
                k = f"{fld}:{term}"
                idf = math.log((1 + n) / (1 + df[k])) + 1
                vec[k] = FIELD_WEIGHTS[fld] * (1 + math.log(tf)) * idf
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        vectors[isbn] = {k: v / norm for k, v in vec.items()}

    index = ItemIndex(books=books, vectors=vectors, features=feats)
    _cache = (key, index)
    return index


def _as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


@dataclass
class Recommendation:
    book: Book
    score: float
    because: Book
    matched: list[str]


@dataclass
class ContentResult:
    items: list[Recommendation]
    recent: list[Book]  # 최근 본 책 (프로필의 근거)
    top_categories: list[str]


def matched_attributes(index: ItemIndex, a: str, b: str) -> list[str]:
    fa, fb = index.features[a], index.features[b]
    out = []
    if set(fa["cat"]) & set(fb["cat"]):
        out.append("같은 분야")
    if set(fa["author"]) & set(fb["author"]):
        out.append("같은 저자")
    if set(fa["pub"]) & set(fb["pub"]):
        out.append("같은 출판사")
    common = sorted(set(fa["tw"]) & set(fb["tw"]), key=len, reverse=True)
    if common:
        out.append(f"‘{common[0]}’ 키워드")
    return out


def recommend_for_user(db: Session, user_id: int, limit: int = 12) -> ContentResult:
    index = build_index(db)
    now = datetime.now(timezone.utc)

    # 사용자-도서 상호작용 가중치
    weights: dict[str, float] = defaultdict(float)
    last_seen: dict[str, datetime] = {}
    for isbn, ts in db.execute(select(ClickEvent.isbn, ClickEvent.created_at).where(ClickEvent.user_id == user_id)):
        ts = _as_utc(ts)
        age = max(0.0, (now - ts).total_seconds() / 86400)
        weights[isbn] += CLICK_WEIGHT * 0.5 ** (age / CLICK_HALF_LIFE_DAYS)
        last_seen[isbn] = max(last_seen.get(isbn, ts), ts)
    for (isbn,) in db.execute(select(CartItem.isbn).where(CartItem.user_id == user_id)):
        weights[isbn] += CART_WEIGHT
    for (isbn,) in db.execute(
        select(OrderItem.isbn).join(Order, Order.id == OrderItem.order_id).where(Order.user_id == user_id)
    ):
        weights[isbn] += PURCHASE_WEIGHT

    seeds = {i: w for i, w in weights.items() if i in index.vectors}
    recent = [index.books[i] for i in sorted(last_seen, key=last_seen.get, reverse=True) if i in index.books][:6]
    if not seeds:
        return ContentResult(items=[], recent=recent, top_categories=[])

    # 프로필 벡터
    profile: Vector = defaultdict(float)
    for isbn, w in seeds.items():
        for k, v in index.vectors[isbn].items():
            profile[k] += w * v
    norm = math.sqrt(sum(v * v for v in profile.values())) or 1.0
    profile = {k: v / norm for k, v in profile.items()}

    cat_weight: Counter = Counter()
    for isbn, w in seeds.items():
        if index.books[isbn].category:
            cat_weight[index.books[isbn].category] += w

    scored = sorted(
        ((cosine(profile, vec), isbn) for isbn, vec in index.vectors.items() if isbn not in weights),
        reverse=True,
    )

    seen_titles = {title_key(index.books[i].title) for i in weights if i in index.books}
    per_author: Counter = Counter()
    items: list[Recommendation] = []
    for score, isbn in scored:
        if score <= 0 or len(items) >= limit:
            break
        book = index.books[isbn]
        tkey = title_key(book.title)
        authors = split_authors(book.author)
        if tkey in seen_titles or any(per_author[a] >= MAX_PER_AUTHOR for a in authors):
            continue
        seen_titles.add(tkey)
        per_author.update(authors)
        because = max(seeds, key=lambda s: cosine(index.vectors[s], index.vectors[isbn]))
        items.append(
            Recommendation(
                book=index.books[isbn],
                score=score,
                because=index.books[because],
                matched=matched_attributes(index, isbn, because),
            )
        )
    return ContentResult(items=items, recent=recent, top_categories=[c for c, _ in cat_weight.most_common(3)])
