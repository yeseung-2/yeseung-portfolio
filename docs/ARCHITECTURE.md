# Architecture

## 목적

포트폴리오 지식(벡터 + 그래프)을 결합한 **HybridRAG**로 질문에 답하고, 출처를 제시합니다.

## 고수준 구조

```text
Next.js ──► FastAPI
              ├─ ingestion/   (검증·청킹)
              ├─ embedding.py  (BGE-M3)
              ├─ database.py   (Neo4j)
              ├─ llm/          (Provider 추상화)
              ├─ retrieval/    (HybridRAG 검색)
              ├─ rag/          (근거 답변·검증)
              └─ Neo4j AuraDB  (읽기 전용 검색)
```

## Phase 02 (완료)

- Neo4j 연결 (Kernel 5.27-aura 확인), `NEO4J_USERNAME`
- LLM Factory: Gemini / OpenAI / Groq, `/health` 는 LLM 없이 동작

## Phase 03 — Ingestion

### 데이터 계약

- 입력: `data/rag_candidate.json` (`schema_version`, `notes[]`, `relations[]`)
- 적재 허용: `visibility=public`, `verified is True`, PII 패턴 없음
- 관계: 양 끝 Note 모두 적재 대상, `status=source_reviewed`, `ingestion_policy.json` 화이트리스트 타입

### 청킹 (평가 전)

| 전략 | 설명 |
|------|------|
| `structure` | Note 1개 = Chunk 1개 (title+text) |
| `markdown_headings` | `##`/`###` 소제목 단위 (D) |
| `recursive_128_20` | max 128 tokens, overlap 20 |
| `recursive_256_40` | max 256 tokens, overlap 40 |

`publication_policy.json`이 ingestion 규칙에 병합됩니다. `profile_hub_note_ids`는 향후 그래프 확장 제한에 사용(설정만 준비).

고립 eligible Note는 탐지만 하고 관계를 만들지 않습니다.

BGE-M3 토크나이저로 길이 검사. 초과 시 분할; **silent truncate 금지**.

### 임베딩

- 모델: `BAAI/bge-m3`, 1024차원, cosine, L2 normalize
- Lazy load, 캐시: `PROJECT_ROOT/.cache/huggingface`, `sentence-transformers`, `torch`
- MPS 가용 시 시도, 실패 시 CPU

### Neo4j 스키마

**Note**: `id`, `type`, `title`, `text`, `source`, `verification_scope`, `visibility`, `verified`, `kb_version`

**Chunk**: `id`, `note_id`, `text`, `chunk_index`, `embedding`, `embedding_model`, `embedding_revision`

**관계**: `(Note)-[:HAS_CHUNK]->(Chunk)`, Note 간 시맨틱 타입(화이트리스트 검증 후 MERGE)

**인덱스**: `portfolio_chunk_embedding` — Chunk.embedding, 1024, cosine

동적 Cypher: 관계 타입은 화이트리스트·정규식 검증 후에만 쿼리 문자열에 포함.

### 스크립트

| 스크립트 | 역할 |
|----------|------|
| `ingest_data.py --dry-run` | 검증·개수·PII, DB/모델 없음 |
| `ingest_data.py --apply` | MERGE 적재 + 부분 적재 검증 |
| `compare_chunking.py` | 토큰 통계·벡터 Recall@5 (평가 JSON) |
| `check_retrieval.py` | Note/Chunk 수, 벡터 인덱스, Top-K, 1-hop |
| `compare_llm.py --dry-run` / `--apply` | 합성 근거 QA 벤치마크 (개인 KB·Neo4j 미사용) |

## Phase 04 — LLM benchmark (합성 데이터)

- 입력: `evaluation/llm_benchmark_questions.json` (가상 인물·10문항)
- 공통 시스템 프롬프트: `app/llm/benchmark/prompt.py` (텍스트 사본 `evaluation/llm_benchmark_system_prompt.txt`)
- 실행: `scripts/compare_llm.py` — Provider Factory 재사용, 문항별 독립 호출
- 출력: `evaluation/results/llm_benchmark/` (원본 응답, 자동 평가, `human_review.csv`, `summary.json`)
- 자동 평가는 JSON·status·인용 ID·금지 주장만 검사; **최종 모델 점수는 사람 평가 전 산출하지 않음**
- `--max-calls`는 **generate 시도 횟수**(성공·실패 포함) 예산; 벤치마크 중 Provider 재시도 비활성
- 검색(RAG retrieval) 성능과 LLM 생성 성능을 분리 평가

## Phase 05 — HybridRAG

읽기 전용 검색과 Provider 생성을 결합한다. 모델 ID는 `LLM_PROVIDER` / `LLM_MODEL`만 사용하며 코드에 고정하지 않는다. 자동 fallback 없음.

### 검색 순서

질문 길이 검사 → 비공개·인젝션 사전 차단(해당 시 LLM 미호출) → BGE-M3 질문 임베딩 → 벡터 검색 → Note 귀속 → 시드 Note의 의미 관계 1-hop(incoming/outgoing) → 이웃 임베딩 유사도로 추가 여부 결정 → 공개·verified 재검증 → 토큰 예산 내 Evidence.

초기값(`RetrievalConfig`, 최적값 아님): vector_top_k 5, graph_seed_top_k 3, graph_max_hops 1, neighbors/seed 10, graph_max_added_notes 3, final_max_notes 8, context_token_budget 2500, min_graph_cosine 0.35, graph_expand_min_seed_score 0.30.

### 점수

- **index_score**: Neo4j cosine 인덱스 점수 `(1 + cosine) / 2`. 진단용이며 정렬에 쓰지 않는다.
- **rank_score**: 벡터·그래프 후보 모두 `cosine(query embedding, stored chunk embedding)`. 관계 weight는 hop에만 기록한다.
- **정렬**: rank_score 내림차순, 동점이면 note_id 오름차순. 그다음 `final_max_notes`와 토큰 예산. 그래프 이웃 상한은 유사도 계산 뒤에 적용한다.
- 비교는 같은 k의 Vector Only와 Hybrid만 한다. Precision은 반환 개수 분모와 요청 k 분모를 둘 다 기록한다.
- 최고 벡터 점수가 `graph_expand_min_seed_score` 미만이거나 시드가 없으면 그래프를 확장하지 않는다.
- `profile_hub_note_ids`는 시드·이웃 확장에서 제외(허브를 통한 추가 탐색 없음). `HAS_CHUNK`는 의미 확장이 아니다.
- 고립 Note는 벡터 검색으로만 들어온다.

### API

`POST /api/v1/chat` body `{question}` → `{request_id, status, answer, citations}`. retrieval trace는 `ADMIN_TRACE_TOKEN`과 `X-Admin-Trace`가 일치할 때만. 검색 실패 503, 생성 실패 502.

### 스크립트

| 스크립트 | 역할 |
|----------|------|
| `chat.py --question` | 로컬 HybridRAG (사용자 실행) |
| `compare_retrieval.py --dry-run` / 본실행 | vector_only vs hybrid. matched-k와 hybrid-k를 다른 지표로 보고 |
| `compare_rag.py` | BEFORE/AFTER 평가. 기본은 API를 호출하지 않음. `--apply`일 때만 생성 호출 |

## Phase 06-1 — RAGAS 표준 평가

프로덕션 검색, 임베딩, 생성은 바꾸지 않는다. 저장된 BEFORE/AFTER `display_answer`만 공식 RAGAS 0.4.4 collections 지표로 채점한다.

평가 코드는 `evaluation/ragas_eval/`, 실행은 `evaluation/scripts/evaluate_ragas.py`다. 가상환경은 `evaluation/.venv-ragas/`이며 `backend/.venv`와 분리한다. 둘 다 Git에 올리지 않는다. 결과도 `evaluation/results/ragas_benchmark/{run_id}/`에 새로 쓰고, 기존 `rag_benchmark` 결과는 수정하지 않는다.

대상 범주는 `simple_fact`, `individual_contribution`, `composite_synthesis`뿐이다. 잘못된 전제, 근거 부족, 모호한 질문, 개인정보, 인젝션은 기존 자체 평가에 남긴다.

Phase 06 결과에는 LLM에 넘긴 문맥 원문이 없다. 스냅샷 필드가 있으면 `exact_snapshot`으로 쓰고, 없으면 저장된 `selected_evidence_ids` 순서와 현재 KB에서 기존 `build_user_prompt` 형식으로 복원한다. 복원본을 exact snapshot이라고 부르지 않는다. 소스 manifest에 KB 해시가 없으면 당시 원문과 같다고 주장하지 않는다. 해시가 있는데 현재 파일과 다르면 문맥 의존 지표는 N/A다.

| 모드 | 지표 |
|------|------|
| BEFORE | Answer Relevancy, Factual Correctness (F1). 문맥 지표는 N/A |
| AFTER | Context Precision (참조 기반 `ContextPrecision`), Context Recall, Faithfulness, Answer Relevancy, Factual Correctness |

문서 ID Recall@K / Precision@K와 RAGAS 점수는 다른 지표다. 실패와 결측은 0으로 바꾸지 않고, 지표들을 평균해 공식 종합 점수로 만들지 않는다.

Judge는 서비스 생성 모델과 분리한다. 기본 후보는 `gemini-3.5-flash`이며, 실패해도 다른 모델이나 제공자로 바꾸지 않는다. 호출은 Gemini의 OpenAI 호환 endpoint `https://generativelanguage.googleapis.com/v1beta/openai/`로만 보낸다. OpenAI SDK는 그 endpoint를 `base_url`로 받는 프로토콜 클라이언트이고, `api.openai.com`으로는 연결하지 않는다. RAGAS `llm_factory`의 provider 인자는 이 프로토콜을 가리키는 `openai`다. 안전 필터는 끄지 않는다. OpenAI SDK `max_retries=0`, instructor `max_retries=0`, `agenerate` 횟수 상한(`--max-calls`)을 둔다. 공통 Judge configuration 오류가 나면 이후 지표는 호출하지 않고 `not_called`로 남긴다. 2문항을 넘는 `--apply`는 synthetic `--preflight`가 같은 모델과 endpoint로 성공한 뒤에만 허용한다.

Answer Relevancy 임베딩은 공식 `HuggingFaceEmbeddings`(`BaseRagasEmbedding`)로 로컬 `BAAI/bge-m3`만 쓴다. 프로젝트 `.cache/sentence-transformers`를 읽고 `local_files_only`와 `HF_HUB_OFFLINE`으로 재다운로드를 막는다. 외부 임베딩 API로는 넘어가지 않는다.

`RAGAS_DO_NOT_TRACK=true`를 켠다. ragas 0.4.4가 실제로 읽는 스위치는 이 변수다. Judge에는 질문, 저장 답변, 기대 정답, 검색 근거가 갈 수 있다. 골드 정답도 같은 전송 제한을 받는다.

## 보안

- 비공개 Note/관계 Neo4j 미적재
- PII 의심 시 해당 Note 제외·경고
- 공개 API에 적재·인프라 상세 미노출