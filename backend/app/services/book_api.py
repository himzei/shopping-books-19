"""공공데이터(국립중앙도서관 ISBN 서지정보 API) 연동 클라이언트.

API 응답 예시 (result_style=json):
{
  "PAGE_NO": "1", "TOTAL_COUNT": "123",
  "docs": [{"TITLE": ..., "AUTHOR": ..., "PUBLISHER": ..., "EA_ISBN": ..., "SET_ISBN": ...,
            "PRE_PRICE": "15,000", "TITLE_URL": "<표지 이미지>", "PUBLISH_PREDATE": "20240101",
            "SUBJECT": "8", "BOOK_SUMMARY_URL": ..., "BOOK_INTRODUCTION_URL": ...}]
}

API 키(BOOK_API_KEY)가 없거나 호출에 실패하면 내장 샘플 데이터로 대체한다.
"""

from __future__ import annotations

import logging
import re

import httpx

from ..config import get_settings
from .sample_books import SAMPLE_BOOKS

logger = logging.getLogger(__name__)

# KDC 주제 분류 (SUBJECT 필드)
KDC_SUBJECTS = {
    "0": "총류", "1": "철학", "2": "종교", "3": "사회과학", "4": "자연과학",
    "5": "기술과학", "6": "예술", "7": "언어", "8": "문학", "9": "역사",
}


def _to_int(value: str | None) -> int:
    digits = re.sub(r"[^\d]", "", value or "")
    return int(digits) if digits else 0


def _strip_tags(value: str | None) -> str:
    return re.sub(r"<[^>]+>", "", value or "").strip()


def normalize_doc(doc: dict) -> dict | None:
    isbn = (doc.get("EA_ISBN") or doc.get("SET_ISBN") or "").strip()
    title = _strip_tags(doc.get("TITLE"))
    if not isbn or not title:
        return None
    price = _to_int(doc.get("PRE_PRICE"))
    return {
        "isbn": isbn,
        "title": title,
        "author": _strip_tags(doc.get("AUTHOR")),
        "publisher": _strip_tags(doc.get("PUBLISHER")),
        # 정가 정보가 없는 도서는 기본가 적용
        "price": price or 15000,
        "cover_url": (doc.get("TITLE_URL") or "").strip(),
        "description": _strip_tags(doc.get("BOOK_INTRODUCTION")),
        "published_date": (doc.get("PUBLISH_PREDATE") or doc.get("REAL_PUBLISH_DATE") or "").strip(),
        "category": KDC_SUBJECTS.get((doc.get("SUBJECT") or "").strip()[:1], ""),
    }


class BookApiClient:
    def __init__(self) -> None:
        self.settings = get_settings()

    @property
    def enabled(self) -> bool:
        return bool(self.settings.book_api_key)

    async def _request(self, params: dict) -> dict:
        query = {
            "cert_key": self.settings.book_api_key,
            "result_style": "json",
            **params,
        }
        async with httpx.AsyncClient(timeout=10.0) as client:
            res = await client.get(self.settings.book_api_url, params=query)
            res.raise_for_status()
            return res.json()

    async def search(self, keyword: str, page: int, size: int) -> tuple[list[dict], int, str]:
        """(도서 목록, 전체 건수, 출처) 반환"""
        if self.enabled:
            try:
                params = {"page_no": page, "page_size": size, "sort": "PUBLISH_PREDATE", "order_by": "DESC"}
                if keyword:
                    params["title"] = keyword
                else:
                    params["start_publish_date"] = "20240101"
                data = await self._request(params)
                books = [b for b in (normalize_doc(d) for d in data.get("docs", [])) if b]
                return books, _to_int(str(data.get("TOTAL_COUNT", len(books)))), "api"
            except Exception as exc:  # noqa: BLE001 - 외부 API 장애 시 샘플로 대체
                logger.warning("도서 API 검색 실패, 샘플 데이터 사용: %s", exc)
        return self._search_sample(keyword, page, size)

    async def get_by_isbn(self, isbn: str) -> dict | None:
        if self.enabled:
            try:
                data = await self._request({"page_no": 1, "page_size": 1, "isbn": isbn})
                for doc in data.get("docs", []):
                    book = normalize_doc(doc)
                    if book:
                        return book
            except Exception as exc:  # noqa: BLE001
                logger.warning("도서 API 상세 조회 실패: %s", exc)
        return next((dict(b) for b in SAMPLE_BOOKS if b["isbn"] == isbn), None)

    @staticmethod
    def _search_sample(keyword: str, page: int, size: int) -> tuple[list[dict], int, str]:
        kw = keyword.strip().lower()
        matched = [
            dict(b)
            for b in SAMPLE_BOOKS
            if not kw or kw in b["title"].lower() or kw in b["author"].lower() or kw in b["category"].lower()
        ]
        start = (page - 1) * size
        return matched[start : start + size], len(matched), "sample"


book_api = BookApiClient()
