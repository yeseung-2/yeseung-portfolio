# Yeseung AI Portfolio

개인 포트폴리오 지식을 기반으로 **근거 있는 질의응답**을 제공하는 HybridRAG 웹 서비스입니다.

## 주요 기능

| 화면 | 내용 |
|------|------|
| 공개 사이트 | 소개 · 프로젝트(work) · 이력서 · 연락/문의 |
| AI 채팅 | 공개된 지식만 검색해 인용과 함께 답변 (Neo4j 벡터 + 그래프 검색) |
| Explorer (`/explore`) | 공개 지식 그래프 탐색 (줌·패닝·노드 선택, 연결 문서 따라가기) |
| Studio (`/studio`) | 관리자 콘솔: 지식 편집·검수·발행, 관계 관리, 프로젝트 표시, 방문자 문의, AI 질문 기록 |

## 기술 스택

| 영역 | 기술 |
|------|------|
| Backend | Python 3.12, FastAPI |
| Frontend | Next.js 16 (App Router), TypeScript, Tailwind CSS |
| Database | Neo4j AuraDB |
| Embedding | BAAI/bge-m3 (1024d) |
| LLM | Gemini / OpenAI / Groq (교체 가능 Factory) |
| 그래프 시각화 | react-force-graph-2d |
| 배포 | Backend: Railway (`railway.json`, `deploy/`) · Frontend: Cloudflare (OpenNext) |

아키텍처: **Modular Monolith** — 자세한 내용은 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## 프로젝트 전용 환경

가상환경·npm·ML 캐시를 전역이 아닌 **저장소 아래**에 둡니다 (`~/.zshrc` 수정 없음).

```bash
source scripts/activate-project-env.zsh   # bash: scripts/activate-project-env.sh
```

| 항목 | 위치 |
|------|------|
| Python venv | `backend/.venv/` |
| npm 패키지 / 캐시 | `frontend/node_modules/` / `.cache/npm/` |
| HuggingFace · sentence-transformers · torch · pip 캐시 | `.cache/*` |

최초 백엔드 설정:

```bash
cd backend
python3 -m venv .venv
source ../scripts/activate-project-env.zsh
pip install -r requirements.txt
```

정리할 때는 저장소 산출물만 지웁니다 (전역 `~/.cache`는 건드리지 않음):

```bash
rm -rf backend/.venv frontend/node_modules frontend/.next .cache backend/.pytest_cache
```

## 로컬 실행

### Backend

```bash
source scripts/activate-project-env.zsh
cd backend
python scripts/run_local_admin.py
```

`run_local_admin.py`는 `backend/.env`를 읽어 127.0.0.1:8000에만 엽니다. `uvicorn app.main:app`을 직접 실행하면 `KNOWLEDGE_*`·`ADMIN_*` 설정이 빠져 관리자 로그인과 공개 API가 503을 반환합니다. 관리자 비밀번호는 `python scripts/set_admin_password.py`로 설정합니다.

Health: <http://127.0.0.1:8000/health>

### Frontend

```bash
cd frontend
cp .env.example .env.local
npm install
npm run dev
```

<http://localhost:3000> · 주요 환경 변수 (`frontend/.env.example` 참고)

| 변수 | 설명 |
|------|------|
| `NEXT_PUBLIC_API_URL` | 브라우저가 호출하는 채팅 API |
| `PORTFOLIO_CONTENT_SOURCE` / `PORTFOLIO_CONTENT_API_URL` | 서버에서 공개 콘텐츠를 읽는 위치 |
| `NEXT_PUBLIC_CHAT_MODE` | `mock`이면 개발 빌드에서 샘플 사용, 그 외·프로덕션은 실제 API |

## 테스트

```bash
cd backend && .venv/bin/pytest -q          # 외부 호출 없는 단위 테스트
cd frontend && npx tsc --noEmit && npm run lint
```

## LLM Provider 교체

`backend/.env`:

```env
LLM_PROVIDER=gemini   # gemini | openai | groq
LLM_MODEL=<모델 ID>
GEMINI_API_KEY=...
```

애플리케이션은 `create_llm_provider(settings)`가 돌려주는 인터페이스(`GenerateOutput`)만 사용하므로 Provider를 바꿔도 코드 수정이 거의 없습니다. `LLM_*`이 비어 있어도 `/health`는 동작하고, 채팅은 503을 반환합니다.

## 지식 그래프 적재

**개인 데이터는 로컬에서만 처리합니다.**

```bash
cd backend
python scripts/check_infrastructure.py            # Neo4j·LLM 연결 확인 (값은 SET/MISSING만 출력)
python scripts/ingest_data.py --dry-run
python scripts/compare_chunking.py --stats-only
python scripts/ingest_data.py --apply --strategy structure --confirm-chunking-selected
python scripts/check_retrieval.py
python scripts/sync_knowledge_base.py --vault /path/to/vault --dry-run
```

- 검증 정책: `publication_policy.json` + `ingestion_policy.json`
- Neo4j: `Note` / `Chunk` / `HAS_CHUNK` + 시맨틱 관계, 벡터 인덱스 `portfolio_chunk_embedding`
- 발행된 문서만 공개 API·검색에 노출되며, 편집·발행은 Studio에서 합니다.

## 방문자 데이터

| 데이터 | 저장 | 보관 |
|--------|------|------|
| 문의 (`Inquiry`) | 내용·상태·답변, 조회 토큰은 해시만 저장 | `INQUIRY_RETENTION_DAYS` (기본 90일), `scripts/purge_expired_inquiries.py` |
| AI 질문 (`ChatQuery`) | 질문·답변 상태·인용 문서. 이메일·전화번호는 가리고 IP는 저장하지 않음 | `CHAT_QUERY_RETENTION_DAYS` (기본 90일) |

두 노드 모두 관계·임베딩이 없어 검색과 공개 그래프에 포함되지 않습니다.

## 보안

- `.env`, API 키, Neo4j 자격 증명은 커밋하지 않습니다. `*.env.example`만 버전 관리합니다.
- `data/`, Obsidian Vault, 평가 원본, `.cache/`는 `.gitignore`로 제외합니다.
- 채팅은 IP 기준 rate limit을 적용합니다.

## 문서

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md)
- [docs/DEVELOPMENT_LOG.md](docs/DEVELOPMENT_LOG.md)
