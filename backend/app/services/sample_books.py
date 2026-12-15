"""API 키가 없거나 외부 API 호출이 실패할 때 사용하는 샘플 도서 데이터."""

SAMPLE_BOOKS: list[dict] = [
    {"isbn": "9788936434267", "title": "소년이 온다", "author": "한강", "publisher": "창비", "price": 15000, "published_date": "20140519", "category": "소설", "description": "1980년 5월 광주를 배경으로 한 장편소설."},
    {"isbn": "9788954651134", "title": "작별하지 않는다", "author": "한강", "publisher": "문학동네", "price": 16800, "published_date": "20210909", "category": "소설", "description": "제주 4·3을 다룬 장편소설."},
    {"isbn": "9788936433598", "title": "채식주의자", "author": "한강", "publisher": "창비", "price": 15000, "published_date": "20071030", "category": "소설", "description": "세 편의 중편으로 이루어진 연작소설."},
    {"isbn": "9788937460449", "title": "데미안", "author": "헤르만 헤세", "publisher": "민음사", "price": 9000, "published_date": "20000801", "category": "고전", "description": "한 청년의 자아 발견을 그린 성장소설."},
    {"isbn": "9788932917245", "title": "어린 왕자", "author": "앙투안 드 생텍쥐페리", "publisher": "열린책들", "price": 9800, "published_date": "20150601", "category": "고전", "description": "어른을 위한 동화."},
    {"isbn": "9788966262472", "title": "클린 코드", "author": "로버트 C. 마틴", "publisher": "인사이트", "price": 33000, "published_date": "20131224", "category": "IT", "description": "애자일 소프트웨어 장인 정신."},
    {"isbn": "9791162241752", "title": "파이썬 코딩의 기술", "author": "브렛 슬라킨", "publisher": "길벗", "price": 32000, "published_date": "20201030", "category": "IT", "description": "똑똑하게 코딩하는 법 90가지."},
    {"isbn": "9788968481475", "title": "모던 자바스크립트 Deep Dive", "author": "이웅모", "publisher": "위키북스", "price": 45000, "published_date": "20200925", "category": "IT", "description": "자바스크립트의 기본 개념과 동작 원리."},
    {"isbn": "9788934972464", "title": "사피엔스", "author": "유발 하라리", "publisher": "김영사", "price": 22000, "published_date": "20151124", "category": "인문", "description": "유인원에서 사이보그까지, 인간 역사의 대담하고 위대한 질문."},
    {"isbn": "9788901219943", "title": "미움받을 용기", "author": "기시미 이치로", "publisher": "인플루엔셜", "price": 14900, "published_date": "20141117", "category": "자기계발", "description": "아들러 심리학을 대화 형식으로 풀어낸 책."},
    {"isbn": "9788925588735", "title": "역행자", "author": "자청", "publisher": "웅진지식하우스", "price": 17500, "published_date": "20220530", "category": "자기계발", "description": "돈·시간·운명으로부터 완전한 자유를 얻는 7단계 인생 공략집."},
    {"isbn": "9791190090018", "title": "불편한 편의점", "author": "김호연", "publisher": "나무옆의자", "price": 14000, "published_date": "20210420", "category": "소설", "description": "청파동 골목 편의점을 무대로 한 따뜻한 이야기."},
    {"isbn": "9788954682152", "title": "달러구트 꿈 백화점", "author": "이미예", "publisher": "팩토리나인", "price": 13800, "published_date": "20200710", "category": "소설", "description": "잠들어야만 입장 가능한 꿈 백화점 이야기."},
    {"isbn": "9788932473901", "title": "총, 균, 쇠", "author": "재레드 다이아몬드", "publisher": "문학사상", "price": 28000, "published_date": "20050101", "category": "인문", "description": "무기·병균·금속은 인류의 운명을 어떻게 바꿨는가."},
    {"isbn": "9788965402602", "title": "코스모스", "author": "칼 세이건", "publisher": "사이언스북스", "price": 18500, "published_date": "20061220", "category": "과학", "description": "우주와 인간에 대한 위대한 탐구."},
    {"isbn": "9788983711892", "title": "이기적 유전자", "author": "리처드 도킨스", "publisher": "을유문화사", "price": 25000, "published_date": "20180420", "category": "과학", "description": "유전자의 관점에서 본 진화론."},
]
