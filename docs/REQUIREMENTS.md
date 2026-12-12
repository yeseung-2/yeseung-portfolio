# Requirements

## 기능 상태

| ID | 기능 | 상태 |
|----|------|------|
| F10 | Health Check | Implemented |
| F05 | LLM Provider 교체 | Implemented |
| F12 | Neo4j 연결 | Tested |
| F13 | 인프라 점검 스크립트 | Tested |
| F14 | JSON 검증·PII·공개 정책 | Implemented |
| F15 | Document-level 청킹 (+ recursive 후보) | Implemented |
| F16 | BGE-M3 임베딩 모듈 | Implemented |
| F17 | Neo4j MERGE 적재·벡터 인덱스 | Implemented |
| F18 | 적재/검색 스모크 스크립트 | Implemented |
| F19 | 청킹 전략 비교 실험 | Implemented |
| F01 | HybridRAG 답변 | Planned |

## Phase 03 검증 기준 (요약)

- 스키마·타입·ID 중복·dangling relation
- `public` + `verified===true` only
- 관계 타입 화이트리스트 (`RELATED_TO`, `PART_OF` 기본)
- PII 패턴 → 해당 Note 제외, 수동 검수
- 멱등 MERGE, 기존 DB 전체 삭제 금지
- 부분 적재 시 실패 보고

## 비기능

| N06 | Neo4j 읽기/쓰기(적재) | Implemented |
| N08 | 프로젝트 캐시 격리 | Implemented |