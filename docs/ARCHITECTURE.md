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

## Phase 07-3D-1 — 지식 관리 스키마와 마이그레이션 설계

관리 계층은 기존 HybridRAG `Note` / `Chunk` 검색과 분리한다. 검색 Cypher는 `:Note`, `:Chunk`, 허용된 의미 관계만 본다. 관리 노드는 `KnowledgeDocument`, `DocumentDraft`, `DocumentRevision`, `PortfolioProject`, `PortfolioSettings`, `DisplayContent`이며, 방향이 있는 관계는 `DOCUMENT_RELATION`의 `relation_type`, `status`, `basis`로 저장한다. 스키마 문장은 정의만 있고 라이브 Neo4j에는 적용하지 않는다.

원본 문서 ID는 그대로 둔다. `PRJ-001-V2` 같은 개발 단계 ID는 문서 ID이고 `DocumentRevision.revision`이 아니다. 스키마 버전과 문서 개정 번호도 별도다.

해시 규칙(`app/knowledge/hashing.py`):

- 본문 원문은 바꾸지 않는다. 해시는 복사본만 Unicode NFC, 줄바꿈 LF, 줄 끝 공백 제거 후 계산한다.
- `content_hash`는 제목과 Markdown 본문이다.
- `embedding_input_hash`는 구조 청킹과 같은 `제목 + 빈 줄 + 본문`이다. 모델 ID와 개정 값은 해시 밖에 둔다.
- `metadata_hash`는 본문을 제외한 정규화 메타데이터다. `source`가 문자열인지 목록인지도 포함한다.

발행은 두 경로다.

| 경로 | 동작 |
|------|------|
| 평가된 ingestion `validate_document` | 기존과 같다. 비공개·미검증은 경고 후 제외. `approved_categories`는 여기서 강제하지 않는다. |
| 관리자 발행 `app/knowledge/publication.py` | 명시적 오류를 반환하고 조용히 빼지 않는다. 정책 파일, 승인 범주, 문서별 범주, 제3자 `anonymized` 선언이 없으면 거절한다. 거절은 기존 발행 개정을 유지한다. |

가시성만으로 승인을 추론하지 않는다. `승인 범주에 있어도 RAG 금지`인 항목은 휴대전화 번호, 이메일, 생년월일 및 나이, 프로필 사진이다. 연락처와 프로필 이미지는 표시 전용이며 RAG 투영에 넣지 않는다. 주민등록번호 패턴과 출생 표현은 관리자 발행 검사에만 추가되어 있고, 평가된 PII 스캐너는 바꾸지 않았다.

볼트 임포터는 YAML `relations`만 관계로 본다. WikiLink, `related`, 파일명은 메타데이터다. `90_Templates`, `91_Export`, `80_Assets`, `START HERE.md`는 제외한다. 기본 내보내기는 파일을 쓰지 않는다.

드라이런은 Neo4j에 쓰지 않고 임베딩을 만들지 않는다. 레거시 벡터는 Note ID가 같다고 재사용하지 않는다. 재사용은 임베딩 입력, 청킹 전략(`structure`, 청크 1개), 모델, 개정 메타데이터가 모두 맞을 때만다. 적용과 복원 진입점은 있어도 이 단계에서는 라이브 쓰기를 거절한다. 백업은 Note·Chunk 속성과 임베딩, `HAS_CHUNK`, 의미 관계, 제약, 인덱스를 담아야 하며 해시만 있는 파일은 거절한다. 평가 스냅샷 파일은 덮어쓰지 않는다.

## Phase 07-3D-2 — 기존 Vault 호환과 적용 준비

기존 YAML은 수정하지 않는다. `app/knowledge/legacy.py`가 승인 문자열을 `legacy_approval`로 보존하고, 관리자 발행 승인은 비워 둔다. 문서 유형별 공개 범주는 후보만 만들고 확인되지 않은 상태로 남긴다. `third_party: anonymized`는 검수자가 해당 결정을 선택한 뒤에만 저장된다.

검색용 본문은 원문과 따로 만든다. 확인된 변환은 `## 연결 노트` 구간 제거다. 그 구간의 목록 줄은 위키링크 외에 다른 문자를 포함하므로 위키링크 재작성 규칙은 넣지 않았다. 생년월일, 연락처, 이메일, 프로필 사진, 주민등록번호, 인증 정보 패턴이 있는 줄은 검색 본문에서 빼며, 정규식이 개인정보 제거를 완료한다고 보지 않는다.

`CONTACT_OF`, `CONTRIBUTION_TO`, `HAS_REVIEW_SCOPE`, `SUMMARIZES`는 관리 그래프에만 남긴다. RAG 허용 목록은 바꾸지 않는다.

오프라인 적용은 승인된 manifest, 원천 지문, 프로젝션 지문이 같을 때만 `OfflineStore`에 반영한다. 라이브 Neo4j 세션이 있으면 거절한다. 검수 보류·비공개·표시 전용은 선택만으로 승격하지 않는다. 복원 검증은 합성 저장소에서 하고, 라이브 복원은 계속 거절한다.

## Phase 07-3D-3 — 로컬 검수와 라이브 적용 경로

검수 API는 `/local-admin/review`다. 클라이언트 호스트가 `127.0.0.1` 또는 `::1`이 아니거나 `X-Forwarded-For`/`Forwarded`가 있으면 403이다. 문서 본문은 요청 시점에만 반환하고 프론트엔드 번들과 `public/`에 넣지 않는다. 검수 진행과 승인 manifest는 `.cache/knowledge-migration/`에 모드 0600으로 저장한다. 그 디렉터리는 0700이다.

`Neo4jMigrationRepository`는 기존 `prepare_migration_actions` 결과를 받는다. 스키마 문과 데이터 변경은 나뉜다. 쓰기 직전에 Note 지문을 다시 읽고, 커밋 뒤 읽기 트랜잭션으로 문서·청크·벡터 인덱스를 확인한다. 검증이 실패하면 성공으로 보고하지 않는다. 복원은 지정한 Note 범위만 되돌리고 데이터베이스 전체를 지우지 않는다. `permit_live`가 없으면 연결 전에 거절한다.

로컬 BGE-M3 캐시의 `refs/main` 커밋과 저장된 개정 문자열이 같지 않으면 초기 적용 계획은 승인된 RAG 문서를 그 로컬 개정으로 다시 임베딩한다. 이 단계에서는 모델을 로드하거나 재임베딩하지 않는다. 운영 데이터베이스에는 적용하지 않는다.

## Phase 07-4F — 운영 관리자와 검색 데이터 소유권

**동시성.** 식별자 유일성은 DB 제약이 보장한다. 문서와 프로젝트 갱신은 노드 쓰기 잠금을 먼저 잡고 `storage_version`을 비교한다. 편집기가 읽은 버전도 함께 보내므로 오래된 화면의 저장은 409 `version_conflict`다. 초안과 개정은 `KnowledgeDocument.state_json` 안에 저장되며 `DocumentDraft`, `DocumentRevision` 노드는 아직 만들지 않는다. 두 라벨의 제약은 준비만 되어 있다.

**소유권 전환.** `GET /api/v1/admin/knowledge/{id}/link-retrieval`은 비교만 하고, `POST`는 그 문서 하나만 전환한다. 조건은 원천 ID, 본문 변환, 기존 Note, Chunk 1개, 관계, 승인 기록이 모두 맞고 관리자가 여섯 항목을 확인한 것이다. 승인은 `검수 처분 = approve`와 게시 검증 통과를 뜻한다. 저장된 개정이 로컬 BGE-M3 커밋과 다르면 재임베딩한다. 제외 문서(PRO-001)로 가는 기존 관계는 비교에서 빼고 승계하지 않는다. 전환은 게시가 아니다. 전환만 된 문서는 검색되지 않는다.

**일괄 게시.** `POST /api/v1/admin/knowledge/publish-batch`는 처분이 `approve`인 문서만 받고(요청당 최대 8개), 임베딩을 한 번에 계산한 뒤 문서마다 트랜잭션 하나로 게시한다. 기존 Note의 소유권 전환도 그 트랜잭션에서 비교하고 처리한다. 이미 게시된 이웃과의 관계는 비교에서 뺀다. `/studio/publish`가 이 API를 쓴다.

**프로필 복구.** `scripts/prepare_profile_candidate.py`가 원본 Vault에서 PRO-001 정화본을 로컬 파일로 만들고, `/studio/profile`에서 검수한 본문만 `display_only` 초안으로 저장한다. 소개 화면에는 쓰이고 검색에는 쓰이지 않는다.

**게시 취소.** 게시된 문서만 취소할 수 있다. 전환된 Note를 취소하면 그 Note와 Chunk, 연결된 기존 관계가 DB에서 삭제된다. 평가 스냅샷 파일은 남는다.

**검색 본문.** 전환과 게시는 같은 변환(`## 연결 노트` 구간 제거)을 쓴다. 벡터 재사용은 Chunk의 입력 해시, 모델, 개정이 모두 같을 때만이다.

**운영 검색.** `Neo4jRetrievalStore(session, operational=True)`는 게시된 관리 Note를 먼저 고른 뒤 코사인 순위를 매긴다. 그래프 확장은 게시가 승계한 관계만 쓴다. 프롬프트 직전에 `recheck_evidence`가 각 Note를 다시 읽고, 게시가 취소됐거나 개인정보 패턴이 있으면 뺀다. 평가 스크립트는 기존 벡터 인덱스 쿼리를 그대로 쓰므로 PRO-001과 미승인 Note가 검색된다. 전환하거나 게시 취소한 문서는 평가 결과도 달라질 수 있다.

## 보안

- 비공개 Note/관계 Neo4j 미적재
- PII 의심 시 해당 Note 제외·경고
- 공개 API에 적재·인프라 상세 미노출
- 관리 계층 드라이런과 백업 파일은 문서 본문을 Git에 넣지 않는다. 백업은 `.cache/knowledge-migration/`에만 둔다.