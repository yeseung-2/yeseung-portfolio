# Yeseung AI Portfolio

개인 포트폴리오 지식을 기반으로 **근거 있는 질의응답**을 제공하는 HybridRAG 웹 서비스입니다.

## 기술 스택

| 영역 | 기술 |
|------|------|
| Backend | Python 3.12, FastAPI |
| Frontend | Next.js (App Router), TypeScript, Tailwind CSS |
| Database | Neo4j AuraDB |
| Embedding | BAAI/bge-m3 (1024d) |
| LLM | Gemini / OpenAI / Groq (교체 가능 Factory) |
| 시각화 | React Flow (예정) |
| 알림 | Telegram Bot API (예정) |

아키텍처: **Modular Monolith**

## 프로젝트 전용 환경 (격리)

시스템 전역(`~/Library/Caches`, `~/.cache/huggingface` 등) 대신 **저장소 루트 아래**에 가상환경·npm·ML 캐시를 둡니다. `~/.zshrc` 는 수정하지 않습니다.

### 활성화 (권장, macOS zsh)

```bash
cd /path/to/00_yeseung-portfolio
source scripts/activate-project-env.zsh
```

bash 사용 시: `source scripts/activate-project-env.sh`

한 번의 `source` 로 다음이 설정됩니다.

| 항목 | 위치 ( `PROJECT_ROOT` = 저장소 루트 ) |
|------|----------------------------------------|
| Python venv | `backend/.venv/` |
| pip 패키지 | `backend/.venv/lib/python3.12/site-packages/` |
| npm 패키지 | `frontend/node_modules/` |
| `HF_HOME` | `.cache/huggingface/` |
| `HF_HUB_CACHE` | `.cache/huggingface/hub/` |
| `SENTENCE_TRANSFORMERS_HOME` | `.cache/sentence-transformers/` |
| `TORCH_HOME` | `.cache/torch/` |
| `PIP_CACHE_DIR` | `.cache/pip/` |
| `npm_config_cache` | `.cache/npm/` |

**전역 vs 프로젝트 격리**

| 전역 (사용 안 함) | 프로젝트 격리 |
|-------------------|---------------|
| `pip install --user`, 시스템 Python site-packages | `backend/.venv` 만 사용 |
| `npm install -g` | `frontend/node_modules` + `npm_config_cache` → `.cache/npm` |
| `~/.cache/huggingface`, `~/torch` 등 | `PROJECT_ROOT/.cache/*` |

최초 백엔드 설정(venv 미생성 시):

```bash
cd backend
python3 -m venv .venv
source ../scripts/activate-project-env.zsh
pip install -r requirements.txt
```

### 안전한 프로젝트 정리 (삭제 가능 범위)

아래만 제거하면 **이 저장소의** 개발 산출물이 정리됩니다. `~/.cache` 등 **전역 캐시는 삭제하지 마세요** (다른 프로젝트가 사용 중일 수 있음).

```bash
rm -rf backend/.venv frontend/node_modules frontend/.next .cache backend/.pytest_cache
```

## 로컬 실행

환경 활성화 후:

### Backend

```bash
source scripts/activate-project-env.zsh
cd backend
python scripts/run_local_admin.py
```

`run_local_admin.py`는 `backend/.env`를 프로세스 환경으로 읽고 127.0.0.1:8000에만 연다. `uvicorn app.main:app`을 직접 실행하면 `KNOWLEDGE_*`와 `ADMIN_*` 설정이 적용되지 않아 관리자 로그인과 공개 API가 503을 반환한다. 종료는 Ctrl-C, 코드 변경 후에는 다시 실행한다.

Health: [http://127.0.0.1:8000/health](http://127.0.0.1:8000/health)

### Frontend

동일 셸에서 `npm_config_cache` 가 적용된 상태로:

```bash
cd frontend
cp .env.example .env.local   # 선택
npm install
npm run dev
```

[http://localhost:3000](http://localhost:3000) 에서 백엔드 `/health` 연결 상태를 확인합니다.

환경 변수 `NEXT_PUBLIC_API_URL` 기본값: `http://localhost:8000`

## 인프라 연결 테스트 (Phase 02)

`backend/.env` 를 채운 뒤, 프로젝트 환경을 활성화하고:

```bash
source scripts/activate-project-env.zsh
cd backend
python scripts/check_infrastructure.py
python scripts/check_infrastructure.py --provider neo4j
python scripts/check_infrastructure.py --provider gemini
python scripts/check_infrastructure.py --provider groq
```

- Neo4j 사용자명 환경 변수: **`NEO4J_USERNAME`** (표준)
- 환경 변수는 **SET / MISSING** 만 출력합니다 (값 미출력).
- Provider별 **인증 / list_models / generation** 상태를 구분해 기록합니다.
- Neo4j: `RETURN 1` 및 `dbms.components()` 읽기 전용 프로브.
- LLM: Provider별 `list_models()` 후 저비용 후보 1개로 `"Reply with exactly: CONNECTION_OK"` 1회 생성 테스트.

## LLM Provider 교체

`backend/.env`:

```env
LLM_PROVIDER=gemini   # gemini | openai | groq
LLM_MODEL=<계정에서 확인한 모델 ID>
GEMINI_API_KEY=...
OPENAI_API_KEY=...
GROQ_API_KEY=...
```

애플리케이션 코드:

```python
from app.config import get_settings
from app.llm import create_llm_provider, GenerateInput

settings = get_settings()
provider = create_llm_provider(settings)
out = provider.generate(
    GenerateInput(
        system_prompt="...",
        user_prompt="...",
        model_id=settings.llm_model or "<explicit-model-id>",
    )
)
```

`LLM_PROVIDER` / `LLM_MODEL` 이 없어도 **GET /health** 는 동작합니다. retrieval·frontend는 Provider 인터페이스(`GenerateOutput`)만 사용하면 교체 시 수정이 최소화됩니다.

단위 테스트(모의 API, 외부 호출 없음):

```bash
cd backend && .venv/bin/pytest -q
```

## 문서

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md)
- [docs/DEVELOPMENT_LOG.md](docs/DEVELOPMENT_LOG.md)

## 보안

- `.env`, API 키, Neo4j 자격 증명, Telegram 토큰은 Git에 커밋하지 않습니다.
- `backend/.env.example`, `frontend/.env.example` 만 버전 관리합니다.
- `data/`, Obsidian Vault, 평가 원본 결과, `.cache/` 는 `.gitignore` 로 제외합니다.
- `.cursorignore` 로 비밀·개인 데이터에 대한 AI 인덱싱을 제한합니다(완전한 보안 경계는 아님).
- Agent 프롬프트·로그·외부 요청에 비밀값·개인정보를 넣지 않습니다.

## 지식 그래프 적재 (Phase 03)

**개인 데이터는 로컬에서만 처리합니다.** Agent는 `data/` 본문을 읽지 않습니다.

```bash
source scripts/activate-project-env.zsh
cd backend
python scripts/ingest_data.py --dry-run
python scripts/ingest_data.py --dry-run --strategy markdown_headings
python scripts/compare_chunking.py --stats-only
cp evaluation/chunking_eval_questions.json.example evaluation/chunking_eval_questions.json
python scripts/compare_chunking.py
# 청킹 전략 확정 후에만 Neo4j 적재:
python scripts/ingest_data.py --apply --strategy structure --confirm-chunking-selected
python scripts/check_retrieval.py
python scripts/sync_knowledge_base.py --vault /path/to/vault --dry-run
```

- 검증: `publication_policy.json` + `ingestion_policy.json`, `source`는 문자열/배열→배열 정규화
- 고립 Note 탐지: dry-run·compare 출력에 **ID와 개수만** (관계 자동 생성 없음)
- `evaluation/chunking_eval_questions.json` · `publication_policy.json`은 Git/Cursor 제외
- 임베딩: `BAAI/bge-m3` (1024d), 캐시 → `PROJECT_ROOT/.cache/`
- Neo4j: `Note` / `Chunk` / `HAS_CHUNK` + 시맨틱 관계, 벡터 인덱스 `portfolio_chunk_embedding`
- 청킹 최종 전략은 **compare_chunking 결과 확인 후** 선택

## 현재 단계

Phase 03: 검증·청킹·임베딩·Neo4j 적재 파이프라인 및 스모크 검색.

HybridRAG 답변 생성, 최종 LLM 선정, 관리자 UI는 이후 단계입니다.