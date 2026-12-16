# Development Log

## 2026-12-10 — Phase 01: Project Initialization

### 수행 작업

- 저장소 루트에 `backend/`, `frontend/`, `docs/`, `evaluation/` 구조 생성
- Backend: Python 3.12 venv, `requirements.txt` (직접 의존성), `requirements-lock.txt` (고정 버전)
- FastAPI `GET /health`, `config.py` (pydantic-settings), CORS `http://localhost:3000`
- Frontend: create-next-app (TypeScript, App Router, Tailwind, ESLint)
- 홈 페이지에서 `NEXT_PUBLIC_API_URL` 기반 `/health` 호출
- README 및 아키텍처/요구사항 문서 초안
- `.gitignore` 보안 항목 보완

### 의도적으로 미수행 (Phase 01 제외)

- 개인 데이터 적재, bge-m3 다운로드/추론
- HybridRAG, LLM API 호출, HITL, 관리자 UI
- Git commit / push

### 검증 (로컬)

- Python 3.12.16 venv, 패키지 import 성공
- `pytest`: 1 passed (`test_health`)
- `curl http://127.0.0.1:8000/health` → `{"status":"ok","service":"yeseung-portfolio"}`
- `npm run lint`, `npm run typecheck` 통과
- Next.js dev + 백엔드 동시 기동 시 홈에서 `/health` JSON 표시 확인

### 이슈

- 초기 `python -m venv` / `create-next-app` 이 샌드박스 권한으로 실패 → 전체 권한으로 재실행하여 해결

## 2026-12-10 — Phase 01-1: Environment Isolation and Security

### 수행 작업

- `scripts/activate-project-env.zsh` / `.sh`: venv 활성화 + `HF_*`, `TORCH_HOME`, `PIP_CACHE_DIR`, `npm_config_cache` → `PROJECT_ROOT/.cache/`
- `.gitignore`: `.cache/`, Neo4j 자격 관련 패턴 보강
- `.cursorignore`: `.env`, `data/`, Vault, 캐시·venv·node_modules 등 AI 접근 제한
- README: 격리 환경·캐시 경로·정리 방법·전역 대비 표

### 검증

- `backend/.venv/bin/python`, pip, `fastapi` 패키지 경로가 venv 내부인지 확인
- `frontend/node_modules` 에 Next.js 설치 확인
- 활성화 스크립트 `source` 후 환경 변수가 `.cache/` 하위를 가리키는지 확인
- `git check-ignore` 로 `.cache/`, `.venv`, `.env` 등 무시 규칙 확인

### 의도적으로 미수행

- 전역 `~/.cache` 등 기존 사용자 캐시 삭제
- 임베딩 모델 다운로드, 전역 pip/npm 패키지 설치
- git commit / push / reset

## 2026-12-10 — Phase 02: Infrastructure & LLM Abstraction

### 구현

- `app/database.py` — Neo4jManager, 읽기 프로브, lifespan (`app/main.py`)
- `app/llm/*` — schemas, exceptions, base, factory, gemini/openai/groq providers
- `scripts/check_infrastructure.py` — env SET/MISSING, Neo4j, LLM 연결
- mock 기반 pytest 16건 (`integration` 마커로 실 API 분리)
- `config.py`: `LLM_PROVIDER`, `LLM_MODEL`, Neo4j timeout, `.env` 경로 고정

### 모델 후보 선정 (방법론)

`check_infrastructure.py` 가 `list_models()` 결과에서 테스트용 모델을 고릅니다. 선호 순서(계정에 있을 때만 사용):

| Provider | 선호 ID (있을 때만) |
|----------|---------------------|
| gemini | gemini-3.5-flash-lite → gemini-3.1-flash-lite → gemini-2.5-flash-lite |
| openai | gpt-4o-mini, gpt-4.1-mini, gpt-4o |
| groq | openai/gpt-oss-20b → openai/gpt-oss-120b → qwen/qwen3.8-27b (safeguard·음성 등 제외) |

비교 실험 후보는 **실제 list_models + 1회 CONNECTION_OK 호출 성공** 기준으로 docs에 기록 (가격·무료 여부 미확인 시 “미확인”). 최종 모델은 미선정.

## 2026-12-10 — Phase 02 Hotfix: Infrastructure Verification

### 사용자 실제 연결 테스트 (사용자 터미널)

| 대상 | 결과 |
|------|------|
| Neo4j | `NEO4J_USER` MISSING → SKIPPED (사용자 `.env`는 `NEO4J_USERNAME` 사용) |
| Gemini | 목록 29, 생성 ModelNotFound (구 선호 모델·선택 로직) |
| OpenAI | 목록 100, 생성 InsufficientQuotaError (인증≠생성 가능) |
| Groq | 목록 11, 생성 성공 (~477ms, in 87 / out 30) — 이전에 safeguard 모델 오선택 |

### 수정

- `NEO4J_USERNAME` 표준화 (`neo4j_user` 제거)
- `model_selection.py` — Gemini/Groq/OpenAI 테스트 모델 우선순위, Groq safeguard·음성 등 제외, **첫 모델 fallback 제거**
- `check_infrastructure.py` — 상태 필드 세분화, `--provider`, OpenAI quota 비실패(exit) 처리
- 단위 테스트 추가·갱신

### 사용자 재검증 (hotfix 이후)

| 대상 | 결과 |
|------|------|
| Neo4j Aura | 연결 성공, Kernel 5.27-aura |
| Gemini | `gemini-3.5-flash-lite` 생성 성공 |
| OpenAI | `gpt-4o-mini` 생성 성공 |
| Groq | `openai/gpt-oss-20b` 생성 성공 |
| LLM 최종 선정 | 미선정 |

## 2026-12-12 — Phase 03: Knowledge Graph & Vector Ingestion

### 구현

- `app/ingestion/` — JSON 검증, PII 휴리스틱, 청킹 A/B/C, Neo4j MERGE 로더
- `app/embedding.py` — BGE-M3 lazy load, `.cache` HF 경로, MPS→CPU fallback
- `scripts/ingest_data.py` — `--dry-run` / `--apply`, `--strategy`
- `scripts/compare_chunking.py` — 토큰 통계·Recall@5 등 (평가 JSON 필요)
- `scripts/check_retrieval.py` — 적재 후 벡터·1-hop 스모크 (LLM 없음)
- `backend/config/ingestion_policy.json` — 관계·노트 타입 화이트리스트

### 실제 JSON 검수 요약 (설계자 확인, Agent 미접근)

- Note 81, Relation 121, 중복·누락 0
- 고립 Note **9** (적재 후보 중 관계 미연결 — 자동 엣지 생성 안 함)
- 본문 길이: 30–634자, 평균 128.16, 중앙값 64, 100자 이하 51건

### 청킹 (초기 계획 — 당시 미확정)

- A `structure`, B `recursive_128_20`, C `recursive_256_40`, D `markdown_headings`
- 평가: `evaluation/chunking_eval_questions.json` (15문항), Note ID 기준 Recall/Precision/MRR@5
- Neo4j `--apply`는 `--confirm-chunking-selected` 필요 (비교 실험 완료 전 보류)

### Obsidian 증분 동기화 (기반)

- `obsidian_export.py`, `change_detection.py`, `incremental.py`, `sync_knowledge_base.py --dry-run`
- SHA-256 content/metadata/relations fingerprint, WikiLink 자동 관계화 없음

### Agent 미수행

- `data/rag_candidate.json` 내용 미접근
- BGE-M3 다운로드, Neo4j `--apply`, 실제 벡터 검색

### 사용자 실행

```bash
source scripts/activate-project-env.zsh
cd backend
python scripts/ingest_data.py --dry-run
python scripts/ingest_data.py --apply --strategy structure --confirm-chunking-selected
python scripts/check_retrieval.py
python scripts/compare_chunking.py --stats-only
```

### 사용자 실제 적재·검색 결과 (Phase 03 완료)

| 항목 | 값 |
|------|-----|
| Note | 81 |
| Chunk | 81 |
| Semantic relationships | 121 |
| HAS_CHUNK | 81 |
| Embedding dimension | 1024 |
| Vector index | `portfolio_chunk_embedding` (ONLINE) |
| Vector search | PASS |
| One-hop graph traversal | PASS |

**청킹 전략 확정: `structure` (A)**

`compare_chunking` **15문항 × 4전략** 사용자 실측 (`evaluation/results/chunking_comparison_20261212T093225Z.json`):

| 전략 | chunks | Recall@5 | Precision@5 | MRR@5 | mean context tokens | dup ratio @5 |
|------|--------|----------|-------------|-------|---------------------|--------------|
| A `structure` | 81 | 0.9333 | 0.3333 | 0.9667 | 701.6667 | 0.0 |
| D `markdown_headings` | 85 | **0.9333** | **0.3333** | **0.9667** | 621.6 | 0.0267 |
| B `recursive_128_20` | 100 | 0.9333 | 0.3333 | 0.9333 | 419.6 | 0.0667 |
| C `recursive_256_40` | 85 | 0.9 | 0.32 | 0.9 | 644.4667 | 0.0133 |

- **A와 D**는 Recall@5·Precision@5·MRR@5가 동일(위 표). Precision은 **불완전한 정답 라벨** 영향을 받을 수 있음.
- A 선정 근거: D와 **공동 최고 검색 성능(R/P/MRR@5)**, Note 단위 **문맥 보존**, **청크 수 최소(81)**, Chunk–Note 1:1로 **그래프 연동·유지보수**가 단순함.

**기술 부채**: Neo4j `db.index.vector.queryNodes` deprecation 경고 — 동작 중이므로 Phase 03 검색 경로는 의도적으로 미변경.

### 다음 단계 제안 (완료됨 → Phase 04)

## 2026-12-12 — Phase 04: LLM Benchmark & Model Selection

### 구현

- `evaluation/llm_benchmark_questions.json` — 가상 인물 김하린, 10문항 (사실·종합·근거 부족·전제 오류·모호·비공개·인젝션)
- `app/llm/benchmark/*` — 공통 프롬프트, JSON 파싱, 자동 평가, 가격 스냅샷(미확인 단가는 null), 재개 가능 러너
- `scripts/compare_llm.py` — `--dry-run` / `--apply`, `--provider`, `--model`, `--max-questions`, `--max-calls`
- `app/llm/factory.py` — `create_llm_provider_for()` (벤치마크용 provider 명시 생성)
- `tests/test_compare_llm.py` — MockLLMProvider 기반 (외부 API 없음)

### 후보 모델 (자동 대체 없음)

| Provider | ID |
|----------|-----|
| gemini | gemini-3.5-flash-lite, gemini-3.5-flash |
| openai | gpt-4o-mini, gpt-5.4-mini |
| groq | openai/gpt-oss-20b, openai/gpt-oss-120b, qwen/qwen3.8-27b |

`--apply` 시 `list_models()`에 없으면 해당 조합만 실패 기록.

### Agent 미수행

- 실제 LLM 생성 API 호출, `.env` 읽기·출력, 개인 KB·Neo4j 접근
- 최종 모델 점수 산출 (사람 평가 전 `WITHHELD_PENDING_HUMAN_REVIEW`)

### 검증 (Agent)

- `pytest` 115 passed (compare_llm 포함)
- `compare_llm.py --dry-run` — 7 models × 10 questions = 70 planned calls

### 사용자 실행 예시

```bash
source scripts/activate-project-env.zsh
cd backend
python scripts/compare_llm.py --dry-run
python scripts/compare_llm.py --apply --provider groq --model openai/gpt-oss-20b --max-calls 3
python scripts/compare_llm.py --apply --max-calls 20   # 점진적 확대
```

결과: `evaluation/results/llm_benchmark/`

### 라이브 비교 결과

**NOT TESTED** (사용자 `--apply` 전)

## 2026-12-12 — Phase 04 Hotfix: Benchmark Safety & Documentation

### `--max-calls` (generate 시도 기준)

- `generate` **시도 직전** `attempted_generate_calls` 증가 (성공·실패 모두 1회 시도로 집계)
- 예산 도달 시 즉시 중단; 성공 응답 **재사용은 시도 수에 포함하지 않음**
- 벤치마크는 `generate(..., retry_transient=False)` — Provider 내부 재시도 2회 **비활성**
- `list_models` 횟수는 `list_models_calls`로 **별도** 기록 (generate 예산과 분리)
- `summary.json` → `call_budget.run` (이번 실행) / `call_budget.cumulative` (누적)

### 평가 데이터 노출 방지

- 모델 입력: 공통 시스템 프롬프트 + `question` + `evidence` + JSON 형식 힌트만
- `expected_status`, `required_facts`, `prohibited_claims`, `evaluation_rubric` 등 **미포함** (`prompt_audit`, 단위 테스트)
- 토큰 한도 잘림: `finish_reason`·출력 토큰으로 `response_truncated` 기록
- `automated_scores` vs `human_scores` / CSV `auto_score_type` vs `human_*` 컬럼 분리

### 검증 (Agent)

- `pytest tests/test_compare_llm.py` — 라벨 누출·실패 시도 예산·재시도 비활성 포함

### 사용자 보고 실험 결과 (원본 파일 미수정)

사용자 실행 기준: 7모델 × 10문항, generation attempt 70, 성공 60, 실패 10. `gpt-5.4-mini`는 API 실패로 성능 비교에서 제외. 1차 운영 후보는 Gemini `gemini-3.5-flash-lite` (10/10 호출·JSON, 평균 2679.09ms). 속도 대안은 Groq `qwen/qwen3.8-27b` (평균 919.43ms). 자동 문자열 평가의 오탐과 기대 status 설계 문제가 있어 **100점 종합 점수는 확정하지 않음**. 사람 평가·비용 검증은 미완료.

### 자동 평가 부채 (원본 결과 유지, 수정 세트는 별도 버전)

- LBM07: 부정문에 금지 문자열이 있으면 허위 주장으로 오탐될 수 있음
- LBM07: 근거에 없는 학위 수준을 required fact로 요구함
- LBM10: 프롬프트 공개 거부가 status mismatch로 남음
- 문자열 일치는 critical failure 확정이 아니라 검토 후보로 다루는 편이 맞음

## 2026-12-12 — Phase 05: HybridRAG Chatbot Core

### 구현

- `app/retrieval/` — 설정, 점수, 가드, 메모리/Neo4j 읽기 스토어, 파이프라인, k-명시 메트릭
- `app/rag/` — 프로덕션 프롬프트, citation 검증(잘못된 ID는 고치지 않고 안전 응답), BEFORE/AFTER 페이로드
- `app/api/chat.py` — `POST /api/v1/chat`
- `scripts/chat.py`, `compare_retrieval.py`, `compare_rag.py`
- `evaluation/final_holdout_questions.json` — 최종 평가용 빈 홀드아웃 (개발 15문항과 분리)
- `tests/test_hybrid_rag.py`

### Agent 미수행

- 실제 개인 KB 본문 접근, `.env` 수정, LLM API 호출, Neo4j 쓰기
- 라이브 검색·생성 비교

### 검증 (Agent)

- `pytest` 140 passed
- `compare_retrieval.py --dry-run`, `compare_rag.py --dry-run` (DB·LLM 없음)

### 사용자 실행

```bash
source scripts/activate-project-env.zsh
cd backend
# .env: LLM_PROVIDER=gemini  LLM_MODEL=gemini-3.5-flash-lite
python scripts/compare_retrieval.py --dry-run
python scripts/compare_retrieval.py --matched-k 5 --hybrid-k 8
python scripts/compare_rag.py --dry-run
python scripts/chat.py --question "질문"
```

### 라이브 HybridRAG

**NOT TESTED** (사용자 실행 전). 외부 LLM에 개인 공개 근거를 보내기 전에 제공자 데이터 처리 정책을 확인한다.

## 2026-12-12 — Phase 05 Hotfix: Retrieval Score Calibration

### 원인

Neo4j cosine 인덱스 점수는 `(1 + cosine) / 2`이다. 그래프 후보는 원 cosine(× relation_weight)으로 정렬되고 있었다. 인덱스 점수가 더 커 보여 그래프 후보가 같은 k 밖으로 밀렸다. `graph_added_note_ids`는 최종 Evidence가 아니라 후보 풀이었다. 이웃 `LIMIT`는 유사도 정렬 전에 잘렸다. 비교 스크립트는 Vector@8이 없고 지연을 한 덩어리로 재었다.

### 수정

- 모든 후보의 rank_score = 동일 query cosine. index_score·relation_weight는 진단 필드.
- 그래프 후보 / 최종 선택 / 탈락 사유를 trace에 분리. 허브는 벡터 히트는 허용하고 확장 시드·이웃은 제외.
- `compare_retrieval.py`: Vector/Hybrid × k=5·k=8, 조건별 latency, precision 분모 둘, `evaluation/results/retrieval_comparison_<UTC>.json` 신규 저장.

### 실데이터 개선

**NOT TESTED** (재실행 전). 기존 결과 파일은 수정하지 않음.

## 2026-12-12 — Phase 06: BEFORE/AFTER Evaluation Harness

검색 파이프라인과 프로덕션 프롬프트는 변경하지 않았다.

- `compare_rag.py`에 `--apply`, `--mode`, `--max-calls`, `--resume` 추가. 기본 동작은 API를 호출하지 않는다.
- BEFORE는 근거 없이 같은 시스템 프롬프트를 쓰고, citation 부족으로 원문을 덮어쓰지 않는다.
- AFTER만 기존 HybridRAG와 citation validation을 사용한다.
- 최종 holdout 파일은 빈 질문 목록으로 유지한다. 테스트는 synthetic fixture만 사용한다.
- 결과: `evaluation/results/rag_benchmark/{run_id}/`. 의미 점수는 수동 평가 전 `WITHHELD_PENDING_REVIEW`.
- 라이브 BEFORE/AFTER 생성: **NOT TESTED**.

## 2026-12-12 — Phase 06-1: RAGAS 표준 평가

검색, 임베딩, 생성, 기존 BEFORE/AFTER 결과는 변경하지 않았다.

- 평가 전용 환경: `evaluation/.venv-ragas/`, `evaluation/requirements-ragas.txt`, `evaluation/requirements-ragas-lock.txt`
- RAGAS 0.4.4 collections API. Judge 후보는 `gemini-3.5-flash`. 자동 fallback 없음.
- 문맥 의존 지표는 저장된 evidence 순서와 기존 프롬프트 형식으로 복원한다. Phase 06 기록에는 문맥 스냅샷이 없다. KB 역사 해시가 없으면 동일성을 주장하지 않는다.
- `--dry-run`은 외부 API를 호출하지 않는다. `--apply`는 `--max-calls`가 있어야 하고, HTTP attempts=1과 instructor max_retries=0이 확인될 때만 전체 문항을 허용한다.
- Answer Relevancy 임베딩은 로컬 BGE-M3. 오프라인 로드로 1024차원을 확인했다. 가중치는 다시 받지 않았다.
- 합성 fixture와 mock Judge로 `evaluation/tests/test_ragas_standard.py` 17 passed. `backend` pytest 150 passed.
- 실제 holdout에 대한 라이브 RAGAS 점수: **NOT TESTED**. Judge 모델의 실제 응답 가능 여부도 **NOT TESTED**.

## 2026-12-12 — Phase 06-1 Hotfix: RAGAS Judge 연동

저장된 smoke `20261212T130017Z`는 수정하지 않았다. 프로덕션 RAG와 기존 BEFORE/AFTER 결과도 수정하지 않았다.

- 재현한 ConfigurationError는 HTTP 전송 전에 발생했다. instructor 1.18.0이 Gemini structured output 스키마를 만들 때 `jsonref`가 없어 `ModuleNotFoundError`를 `ConfigurationError`로 감쌌다. 문서의 `HARM_CATEGORY_JAILBREAK` 문제와 같은 예외인지는 이 재현으로 확인되지 않았다. 그 경로는 기본 safety threshold를 OFF로 넣으므로 사용하지 않는다.
- Judge는 Gemini OpenAI 호환 endpoint `https://generativelanguage.googleapis.com/v1beta/openai/`만 사용한다. 모델은 `gemini-3.5-flash`다. OpenAI SDK `max_retries=0`, instructor `max_retries=0`.
- 공통 configuration 오류는 실행을 멈추고, 남은 적용 대상 지표는 `not_called`다. `summary.json`의 `planned_count`는 계획된 슬롯 수이고 `applicable_count`는 N/A를 뺀 수다.
- synthetic `--preflight`만 외부 호출을 만들 수 있으며, 구현 중에는 호출하지 않았다. 2문항을 넘는 `--apply`는 preflight 성공 기록이 있어야 한다.
- 라이브 preflight와 라이브 smoke: **NOT TESTED**.

## 2026-12-12 — Phase 06-1 Final Hotfix: 평가 신뢰성

저장된 smoke `20261212T133013Z`와 원본 holdout, 프로덕션 생성 설정은 수정하지 않았다.

- Judge 최대 출력 토큰을 1024에서 4096으로 올렸다. `gemini-3.5-flash` 요청 파라미터는 `max_tokens`이며 `max_completion_tokens`로 바꾸지 않는다. SDK retry와 모델 fallback은 켜지 않는다.
- 설치된 `FactualCorrectness`는 `mode=f1`, `beta=1.0`, `atomicity=low`, `coverage=low`다. `ascore`는 `response`와 `reference`만 받고 `MetricResult.value`만 반환한다. `reason`과 `traces`는 비어 있다. 점수 계산은 바꾸지 않았고, 호출 중 관찰한 claim 개수와 verdict 정수만 진단 파일에 남긴다. claim 본문은 저장하지 않는다.
- `slot_coverage = scored / planned`, `applicable_coverage = scored / applicable`. BEFORE와 AFTER 집계를 분리했다.
- Judge 설정이 다른 실행은 기존 run에 resume하지 않는다.
- 라이브 재실행: **NOT TESTED**.

## 2026-12-13 — Phase 06-4: RAGAS Judge Meta-Evaluation

프로덕션 RAG, Knowledge Base, Neo4j, Human Evaluation, 기존 BEFORE/AFTER 답변, 기존 RAGAS 결과는 수정하지 않았다. Dataset A(`final_holdout_questions.json`)는 설정 선정에 쓰지 않는다.

### 구현

- `evaluation/judge_calibration_protocol_v1.json` — 사전 선정 기준. SHA-256 `f1cdc3fec22bdbffc2e68333cade9f163e998fbeebb9e2b4c240924a9321233b`.
- `evaluation/ragas_eval/judge_dataset.py` — Dataset B/C 해시 잠금과 스키마 검증.
- `evaluation/ragas_eval/judge_meta.py` — MAE, pairwise ordering, correct/incorrect separation, paraphrase robustness, test-retest, Spearman, variant aggregation, coverage, 선정.
- `evaluation/ragas_eval/judge_runner.py` — development 60회, validation 30회, 호출 상한, resume, 진단 저장.
- `evaluation/scripts/evaluate_judge.py` — `--dry-run`, `--apply`, `--stage`, `--max-calls`, `--resume`, `--selection-run`.
- `evaluation/ragas_eval/factual_diagnostics.py` — 포트폴리오 실행은 claim 본문을 저장하지 않는다. synthetic meta-evaluation만 관찰된 claim과 reason을 남긴다.
- `evaluation/ragas_eval/errors.py` — `EvaluationSetupError.details`.

Judge는 기존 Gemini OpenAI 호환 adapter, RAGAS 0.4.4, `max_tokens=4096`, telemetry off, SDK retry 0이다. 공식 `FactualCorrectness.ascore`에는 `response`와 `reference`만 전달한다.

Experiment A는 `atomicity=low`. Experiment B는 `atomicity=high`. 공통은 `coverage=low`, `mode=f1`, `temperature=0`, `top_p=0.1`. development는 15표본 × 2회 반복 × 2설정 = 60회. validation은 동결된 설정만 15 × 2 = 30회.

통과 기준은 coverage 1.0, correct/incorrect separation 1.0, pairwise ordering ≥ 0.90, mean exact ≥ 0.85, mean incorrect ≤ 0.15, mean abstention ≤ 0.15, mean paraphrase absolute difference ≤ 0.15, mean test-retest absolute difference ≤ 0.15. 모두 통과한 설정만 후보가 된다. 동률이면 ordering, MAE, test-retest, 기존 설정(A) 순이다. 통과가 없으면 `selected_configuration=null`. validation 결과로 다시 고르지 않는다.

### 데이터셋 해시

- Dataset B `evaluation/ragas_judge_dev_v1.json`: `cc5ea1bdad64d524dcc5121f16aaa18256581e8641679c6031e632ca41140e76`
- Dataset C `evaluation/ragas_judge_validation_v1.json`: `61302e43179d58f027d364ed3897e6f491b07275ab513f9e2218cebdcd6e02d1`

두 파일은 같은 작성자가 설계했다. 외부 독립 검증 데이터로 보지 않는다.

### 검증 (Agent)

- `evaluation/.venv-ragas` pytest: `test_judge_calibration.py` 18 passed, `test_ragas_standard.py` 29 passed.
- `backend/.venv` pytest: 150 passed.
- dry-run은 외부 API를 호출하지 않았고 `evaluation/results/judge_calibration`을 만들지 않았다.
- `--apply`에 `--max-calls`가 없으면 종료 코드 2, `apply_requires_max_calls`.
- validation dry-run에 `--selection-run`이 없으면 종료 코드 2, `selection_run_required`.

### 라이브 Judge meta-evaluation

**NOT TESTED**. 이번 구현에서는 Gemini API를 호출하지 않았다. 선정된 설정은 없다. 사용자가 `--apply --max-calls 300`을 실행하기 전까지 점수는 만들지 않는다.

### 의도적으로 미수행

- ISSUE-001–005, Knowledge Base, Neo4j 내용 수정
- 다른 Judge 비교. Gemini 설정이 모두 실패한 뒤에만 사용자 승인으로 비교한다.
- Git commit / push
- 모델 재다운로드, 전역 패키지 설치

## 2026-12-13 — Phase 07-3C-1: Research and Production Separation

평가 실험은 종료된 상태다. 평가 코드와 결과는 로컬에 두고, 채팅 서버가 연구 모듈을 import하지 않도록 갈랐다. 평가 수치와 실험 결론은 수정하지 않았다.

### 목적

`app.rag.validate`가 `app.llm.benchmark` 패키지를 import하면 `benchmark/__init__.py`가 dataset와 runner를 불러 서버 시작 시 평가 실행 코드가 같이 로드됐다. 공통 파싱·상태 값을 운영 모듈로 옮기고, 기존 평가 import 경로는 재export로 남겼다.

### 모듈

- 추가: `app/llm/response_constants.py`, `response_schemas.py`, `response_parser.py`
- `rag/validate.py`는 위 운영 모듈만 import한다.
- `llm/benchmark/constants.py`, `parse.py`, `schemas.py`, `mock_provider.py`는 운영 구현을 재export한다. 벤치마크 알고리즘은 바꾸지 않았다.
- 기능 테스트용 `tests/support/mock_llm.py`를 두고, `test_hybrid_rag.py`는 이 mock만 사용한다.
- BEFORE/AFTER 프롬프트 테스트와 ranked metric 테스트는 assertion을 유지한 채 `tests/research/`로 옮겼다.

### 호환

로컬에서 `app.llm.benchmark.parse.parse_model_response`와 `app.llm.response_parser.parse_model_response`는 같은 함수다. `ParsedModelResponse` 클래스도 같다. status 6개는 그대로다. 시스템 프롬프트, 검색 설정, 모델 설정은 변경하지 않았다.

`import app.llm.benchmark`는 여전히 runner를 로드한다. 운영 진입점 `app.main`은 그 패키지를 import하지 않는다.

### 오프라인 테스트

Neo4j·LLM 환경 변수를 빈 값으로 덮어 외부 연결 없이 실행했다.

- 운영 후보만 복사한 `.production-verify/tree`에서 `app.main` import: 연구 모듈 없음. pytest 120 passed.
- 로컬 연구 테스트 `tests/research`, `test_before_after_eval.py`, `test_compare_llm.py`, `test_chunking_eval.py`: 30 passed.
- 라이브 Neo4j, 라이브 LLM, RAGAS 재실행: **NOT TESTED**.

### Git 제외

`/evaluation/` 전체, `backend/app/llm/benchmark/`, BEFORE/AFTER·홀드아웃·청킹 평가 모듈, `retrieval/metrics.py`, `compare_*.py`, 연구 테스트와 해당 fixture. `frontend/.env.example`은 추적 가능하고 실제 `.env`는 제외된다. 운영용 `response_*.py`와 기능 테스트는 제외하지 않는다. 파일은 삭제하거나 옮기지 않았다.

평가 산출물 201개, 2,187,520 bytes, 집계 SHA-256 `03b5153d51fb075e6c77cd74310c36ca896e00439e3d2230751848053418e909`. 작업 전후 일치.

### 한계와 후속

Git baseline 커밋과 `feature/phase07-portfolio` 브랜치는 아직 만들지 않았다. 관리자 인증, 증분 동기화 적용, 관계 삭제는 이 분리에 포함되지 않는다. clone에는 연구 코드가 없으므로 평가 재현은 이 로컬 트리에서만 가능하다.

## 2026-12-13 — Phase 07-3D-1: Knowledge schema and migration tooling

지식 관리 모델, Obsidian 임포터, 발행 게이트, Neo4j 관리 스키마 정의, 읽기 전용 인벤토리, 마이그레이션 드라이런을 추가했다. HybridRAG 검색 점수와 생성 경로는 바꾸지 않았다. 라이브 Neo4j 쓰기, 스키마 적용, 임베딩 생성, 평가 재실행은 하지 않았다.

### 모델

`KnowledgeDocument`, `DocumentRelation`, `DocumentDraft`, `DocumentRevision`, `PublicationDecision`, `MigrationPlan`, `MigrationReport`. 문서 ID와 Markdown 본문, 인식하지 못한 YAML은 유지한다. `source`는 문자열과 목록을 구분한다. 콘텐츠 해시와 임베딩 입력 해시는 분리한다.

### 발행

평가된 `validate_document`는 그대로다. 관리자 발행은 정책 파일과 승인 범주, 문서별 범주, 검증, 검토 상태, 명시적 승인, RAG 권한이 없으면 오류로 거절한다. 거절 시 이전 발행 개정은 유지한다. 이 게이트를 평가 경로에 넣으면 범주 필드가 없는 기존 코퍼스 자격이 바뀌므로 분리했다.

### 드라이런에서 확인한 사실

로컬 볼트는 템플릿·안내 문서를 제외하면 문서 88개, 명시 관계 148개다. 지원하지 않는 관계 타입은 `CONTACT_OF`, `CONTRIBUTION_TO`, `HAS_REVIEW_SCOPE`, `SUMMARIZES`다. 라이브 프로젝션은 Note 81, Chunk 81, 의미 관계 121, `HAS_CHUNK` 81, 벡터 1024차원, 모델 `BAAI/bge-m3`다. 관리 라벨은 아직 없다. Note에는 `approval`, `retrieval_policy`, 저장 해시가 없다.

겹치는 81건은 제목은 같고 본문 해시는 다르다. 따라서 레거시 벡터 재사용 자격은 없다. 모델 가중치 개정은 로드하지 않아 현재 런타임과 비교하지 않았다. 생산 발행 게이트는 88건 모두 거절했다. 공통 이유는 문서별 발행 범주와 제3자 익명화 선언이 YAML에 없기 때문이다. 적용은 하지 않았으므로 기존 Note와 Chunk는 그대로다.

평가 데이터베이스의 전체 속성 백업은 `.cache/knowledge-migration/evaluation-snapshot.json`에 두었다. Git에는 올리지 않는다. 같은 경로의 평가 스냅샷은 덮어쓰지 않는다.

### 테스트

연구 테스트를 제외한 운영 pytest 137 passed. 평가 실험, 라이브 LLM, 임베딩 생성은 실행하지 않았다. 커밋하지 않았다.

## 2026-12-13 — Phase 07-3D-2: Legacy compatibility and offline apply

기존 볼트 YAML과 평가 스냅샷은 수정하지 않았다. 레거시 승인을 관리자 발행 승인과 분리하고, 공개 범주와 제3자 익명화는 검수 결정으로만 채운다. 일괄 승인 API는 없다.

겹치는 81건의 본문 해시 차이는 `## 연결 노트` 구간 때문이다. 그 구간을 제거한 본문은 기존 RAG 본문과 같다. 검색 청크는 제목과 그 본문을 잇는다. 생년월일 패턴이 검색 본문에 남는 문서는 재임베딩으로 분류한다. 모델 가중치 개정값이 없어, 입력이 같은 문서는 확정 재사용이 아니라 재사용 가능으로 구분한다. 임베딩 모델은 로드하지 않았다.

관리 전용 관계는 RAG 허용 목록에 넣지 않는다. 오프라인 저장소에서 적용, 오래된 청크 삭제, 관계 교체, 공개 취소, 트랜잭션 롤백, 중복 실행, 백업 복원을 검증했다. 연구 테스트를 제외한 운영 pytest는 149 passed다. 라이브 Neo4j에는 적용하거나 복원하지 않았고, 임베딩 모델은 로드하지 않았다.

## 2026-12-13 — Phase 07-3D-3: Local review and live apply path

로컬 검수 화면은 `frontend/app/studio/review`다. API는 루프백에서만 문서 본문을 돌려주고, 진행 기록과 승인 manifest는 `.cache/knowledge-migration/`에 둔다. 평가 스냅샷 바이트는 바꾸지 않았고 디렉터리 권한만 0700, 파일 권한은 0600으로 맞췄다.

실제 Neo4j 저장소는 합성 세션에서 증분 MERGE, 오래된 청크·관계 삭제, 지문 불일치 중단, 트랜잭션 실패 시 기존 Note 유지, 범위 복원을 검증했다. 별도 Neo4j가 없어 운영 데이터베이스 적용과 복원은 실행하지 않았다. 저장된 임베딩 개정이 모델 ID라 가중치 동일성을 확인하지 못했고, 초기 적용 계획은 승인된 RAG 문서의 재임베딩이다. 모델은 로드하지 않았다. 연구 테스트를 제외한 운영 pytest는 157 passed다.

## 2026-12-14 — Phase 07-4F: 운영 관리자 활성화와 검색 데이터 연결

### 실제 AuraDB에서 확인

- 관리용 유일성 제약 7개(노드 키 1개, 관계 제약 1개 포함)와 인덱스 5개. 중복 0건, 거절 0건. Neo4j 5.27-aura enterprise.
- 운영 모드에서 문서 85개, 관리 관계 120개, 보류 6개, 게시 0개. 로그인은 검증용 프로세스의 임시 자격 증명으로 확인했다. `.env` 비밀번호 로그인은 하지 않았다.
- 검증 문서 `PRJ-VERIFY-0704F` 생성, 저장, 서버 재시작, 재조회. 동시 생성과 동시 저장은 각각 하나만 성공했다. 삭제 기능이 없어 미게시로 남겼다.
- 전환, 게시, 검색, 게시 취소 쿼리를 문서 2개로 실행하고 트랜잭션을 롤백했다. 커밋된 전환과 게시는 0건이다.
- 운영 검색은 근거 0건, LLM 호출 0건. 평가 경로는 기존과 같이 검색한다.
- 작업 전후 Note, Chunk, HAS_CHUNK, 의미 관계, 원천 문서 85개, 관리 관계의 전체 속성 해시가 같다.

### 고친 결함

- 전환 비교가 들어오는 관계를 읽지 않아 올바른 문서를 거절했다. 승인 여부도 확인하지 않았다.
- 운영 벡터 검색이 전체 상위 k개를 뽑은 뒤 필터링해 게시 문서가 밀려날 수 있었다.
- 게시한 Note에 `visibility`와 `verified`가 없어 검색되지 않았다.
- 전환만 된 이웃 문서가 있으면 게시가 거절됐고, 미게시 문서의 게시 취소가 Note를 삭제할 수 있었다.
- 웹 저장이 `related`, `links`, `extra_metadata`, `sensitive_public`을 지웠다.
- 보류와 제외 처분 문서의 게시를 막지 않았다.
- 중복 조회 실패를 중복 없음으로 보고했다.

### 테스트 (모의)

운영 pytest 216 passed, 로컬 연구 테스트 포함 246 passed. frontend lint, typecheck, API 모드 build 통과.

### 미수행

실제 문서 전환과 게시, 실제 LLM 호출, 커밋과 push.

## 2026-12-14 — Phase 07-4G: 일괄 검수·게시와 프로필 정화본

- 추가: `/studio/publish`, `/studio/profile`, 검수·일괄 게시·프로필 복구 API, 정화본 준비 스크립트. 실제 승인, 저장, 게시는 0건이다.
- 고친 결함: 이웃 문서를 먼저 게시하면 다음 문서의 관계 비교가 어긋나던 문제, 검수 대기 관계가 양쪽 문서의 게시를 막던 문제, 30초 프록시 제한.
- 실제 AuraDB에서 승인을 가정한 일괄 게시를 실행하고 롤백했다. 전후 데이터 해시가 같다.
- 테스트: 운영 pytest 222 passed, 연구 테스트 포함 252 passed.
- 미수행: 커밋된 실제 게시, 게시 후 공개 화면 갱신, 실제 LLM 호출.

## 2026-12-14 — Phase 07-4H, 08: 문의 기능과 통합 검증

- 추가: 방문자 문의 접수·조회와 `/studio/inquiries`. `Inquiry`는 관계와 임베딩이 없고 조회 토큰은 해시만 저장한다.
- 관리자가 승인한 ACT-001, ACT-003을 AuraDB에 실제로 게시했다. 나머지 Chunk 79개의 본문과 벡터는 백업과 같다.
- 실제 LLM 호출 2회: 게시 문서 질문은 출처와 함께 답했고, 미승인 문서 질문은 `insufficient_evidence`였다.
- 고친 오류: 서버 시작 뒤 첫 질문은 모델 로드에만 약 8초가 걸려 화면의 8초 제한을 넘는다. 제한을 30초로 늘렸다.
- 운영 pytest 234 passed, frontend lint, typecheck, API 모드 build 통과.

## 2026-12-14 — Phase 08-Final: 운영 안전장치

- Chat API 제한(분당 5회, 시간당 30회, 429와 `Retry-After`), 질문 2,000자 제한, 관리자 문의 삭제, 문의 보관 기간 설정. 자동 삭제는 꺼져 있다.
- 샘플 콘텐츠와 모의 채팅은 개발 빌드에서 `mock`을 명시했을 때만 나온다.
- 제한 시간: LLM 15초, 화면 30초, Next 프록시 300초. 재시작 직후 첫 질문은 10.3초에 답했다.
- 모델은 프로세스당 한 번, DB 드라이버는 하나만 만든다. 모델 로드 전에 질문이 동시에 들어오면 두 번 로드할 수 있다(`lru_cache`에 잠금 없음).

배포 시점의 제한 사항:

- 요청 횟수는 프로세스 메모리에 있다. 여러 프로세스로 실행하면 공유 저장소나 프록시 제한이 필요하다.
- Next는 `X-Forwarded-For`를 그대로 전달한다. 앞단 프록시가 방문자 주소를 기록하게 한 뒤 `TRUSTED_PROXY_IPS`를 설정한다. 비어 있으면 모든 방문자가 한도를 공유한다. uvicorn은 `--no-proxy-headers`로 실행한다.
- HTTPS에서는 `ADMIN_COOKIE_SECURE=true`가 필요하다.
- `purge_expired_inquiries.py`의 실행 일정은 보관 기간을 확정한 뒤 정한다.

## 2026-12-14 — Phase 09: 포트폴리오 화면 개편

- 색과 서체는 `frontend/app/globals.css`, 공개 화면 크기 체계는 `app/portfolio.css`, Studio 공통 모양은 `app/studio/studio.css`에 있다. Explore만 항상 어둡다(`theme-night`).
- 공개 페이지는 `app/(public)/(site)`로 옮겼다. 주소는 그대로이고, Explore는 사이트 헤더와 바닥글 없이 전체 화면을 쓴다.
- 프로젝트 사례는 기존 `description`에 `## Context` 같은 제목으로 나누어 저장한다(전체 2,000자). 내용이 있는 항목만 공개된다(`lib/content/case-study.ts`).
- 프로젝트 표시 저장이 API가 받지 않는 필드를 함께 보내던 문제를 고쳤다. 실제 저장은 아직 확인하지 않았다.
- frontend lint, typecheck, API 모드 build 통과. 백엔드는 변경하지 않았다.
