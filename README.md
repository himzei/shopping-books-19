# 공공데이터포털(data.go.kr) / 국립중앙도서관 ISBN 서지정보 API 인증키

# 비워두면 내장 샘플 도서 데이터로 동작합니다.

BOOK_API_KEY=
BOOK_API_URL=https://www.nl.go.kr/seoji/SearchApi.do

# JWT 서명 키 (운영 환경에서는 반드시 변경)

SECRET_KEY=change-me-in-production
ACCESS_TOKEN_EXPIRE_MINUTES=1440

DATABASE_URL=sqlite:///./bookstore.db
CORS_ORIGINS=http://localhost:3000

# 책방 — 온라인 서점

공공데이터포털(data.go.kr)에 등록된 **국립중앙도서관 ISBN 서지정보 API**로 도서 정보를 가져오는 온라인 서점입니다.

| 구분     | 스택                                                                               |
| -------- | ---------------------------------------------------------------------------------- |
| Backend  | FastAPI · SQLAlchemy 2 · SQLite · JWT 인증 · httpx                                 |
| Frontend | Next.js 16 (App Router, Cache Components) · React 19 · Tailwind CSS 4 · TypeScript |

## 주요 기능

- 도서 목록 / 검색(도서명) / 페이지네이션 / 상세
- 회원가입 · 로그인 (JWT, PBKDF2 비밀번호 해시)
- 장바구니 (담기, 수량 변경, 삭제)
- 주문 / 모의 결제, 주문내역 조회
- API 키가 없거나 외부 API 장애 시 내장 샘플 도서 16권으로 자동 대체

## 실행 방법

### 1. Backend (http://localhost:8000)

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env          # macOS/Linux: cp .env.example .env
uvicorn app.main:app --reload --port 8000
```

API 문서: http://localhost:8000/docs

### 2. Frontend (http://localhost:3000)

```bash
cd frontend
npm install
npm run dev
```

`frontend/.env.local`의 `NEXT_PUBLIC_API_URL`로 백엔드 주소를 지정합니다 (기본값 `http://localhost:8000`).

## 공공데이터 API 키 설정

1. [공공데이터포털](https://www.data.go.kr) 또는 [국립중앙도서관 서지정보유통지원시스템](https://www.nl.go.kr/seoji/)에서 ISBN 서지정보 API 활용신청 후 인증키 발급
2. `backend/.env`에 입력 후 백엔드 재시작

```env
BOOK_API_KEY=발급받은_인증키
BOOK_API_URL=https://www.nl.go.kr/seoji/SearchApi.do
```

`GET /api/health`의 `book_source` 값이 `api`이면 실제 API를 사용 중입니다.
다른 공공데이터 도서 API를 쓰려면 `backend/app/services/book_api.py`의 `_request` / `normalize_doc`만 수정하면 됩니다.

## API 엔드포인트

| Method       | Path                                                                               | 설명                                                                       | 인증 |
| ------------ | ---------------------------------------------------------------------------------- | -------------------------------------------------------------------------- | ---- |
| GET          | `/api/books?q=&page=&size=`                                                        | 도서 검색/목록                                                             |      |
| GET          | `/api/books/{isbn}`                                                                | 도서 상세                                                                  |      |
| POST         | `/api/auth/signup`                                                                 | 회원가입 (JSON)                                                            |      |
| POST         | `/api/auth/login`                                                                  | 로그인 (form: username, password)                                          |      |
| GET          | `/api/auth/me`                                                                     | 내 정보                                                                    | ✓    |
| GET/POST     | `/api/cart`                                                                        | 장바구니 조회 / 담기                                                       | ✓    |
| PATCH/DELETE | `/api/cart/{item_id}`                                                              | 수량 변경 / 삭제                                                           | ✓    |
| GET/POST     | `/api/orders`                                                                      | 주문내역 / 주문하기                                                        | ✓    |
| GET          | `/api/orders/{id}`                                                                 | 주문 상세                                                                  | ✓    |
| POST         | `/api/events/click`                                                                | 도서 클릭(상세 조회) 기록                                                  | ✓    |
| GET          | `/api/recommendations/popular?sort=score\|sales\|views&days=30&limit=10&category=` | 인기도 기반 추천                                                           |      |
| GET          | `/api/recommendations/content?limit=12`                                            | 콘텐츠 기반 추천 (본 책과 속성이 비슷한 책)                                | ✓    |
| GET          | `/api/recommendations/also-bought/{isbn}?limit=6`                                  | 협업 필터링: 이 상품을 본 고객이 함께 산 상품 (로그인 시 취향 가중)        | 선택 |
| GET          | `/api/recommendations/bundles/{isbn}?limit=4`                                      | 연관 규칙(Apriori): 주문에서 함께 구매되는 조합 · support/confidence/lift  |      |
| GET          | `/api/recommendations/ai?limit=6`                                                  | 행동 기반 AI추천: 클릭·조회수·체류시간·장바구니·구매 가중 + 아이템 기반 CF | 선택 |
| POST         | `/api/events/dwell`                                                                | 도서 상세 체류시간(초) 기록                                                | ✓    |

## 디렉터리 구조

```
backend/app/
  main.py            FastAPI 앱, CORS, 라우터 등록
  config.py          환경변수 설정
  models.py          User, Book(캐시), CartItem, Order, OrderItem
  security.py        비밀번호 해시, JWT
  routers/           books, auth, cart, orders
  services/
    book_api.py      공공데이터 API 클라이언트 + 응답 정규화
    sample_books.py  샘플 데이터
frontend/src/
  app/               /, /books/[isbn], /login, /signup, /cart, /checkout, /orders
  components/        Header, BookCard, BookCover, AddToCartButton, AuthForm, RequireAuth
  lib/               api.ts (API 클라이언트·타입), auth-store.ts (로그인/장바구니 상태)
```

## 추천용 테스트 데이터

테스트 유저 100명과 클릭(상세 조회) 로그, 체류시간, 장바구니, 주문 데이터를 생성합니다.
도서 인기도(롱테일), 유저별 선호 분야, 함께 구매되는 도서 쌍, 클릭 → 장바구니 → 구매 순서가 반영되어 있습니다.

```bash
cd backend
.venv\Scripts\python -m scripts.seed_test_users           # 생성 (이미 있으면 중단)
.venv\Scripts\python -m scripts.seed_test_users --reset   # 테스트 유저 삭제 후 재생성
```

- 계정: `tester001@example.com` ~ `tester100@example.com` / 비밀번호 `test1234`
- 클릭 로그 테이블: `click_events (user_id, isbn, created_at)` — 로그인 사용자가 도서 상세를 볼 때 `POST /api/events/click`으로도 쌓입니다.
- 체류시간만 다시 만들려면 `.venv\Scripts\python -m scripts.seed_dwell` (기존 클릭/주문은 유지)
- 시드(42)가 고정되어 있어 같은 도서 캐시라면 같은 데이터가 생성됩니다.
