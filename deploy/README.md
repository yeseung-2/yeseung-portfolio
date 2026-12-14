# 배포

Frontend는 Cloudflare Workers, Backend는 Railway(Docker)다. 빌드 설정은 루트의
`railway.json`, 이미지에 들어가는 파일은 `.dockerignore` 허용 목록이 정한다.

## Railway Variables

| 이름 | 필수 | 값 |
|---|---|---|
| `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD` | 예 | AuraDB 접속 정보 |
| `GEMINI_API_KEY` | 예 | Gemini 키 |
| `LLM_PROVIDER`, `LLM_MODEL` | 예 | `gemini`, `gemini-3.5-flash-lite` |
| `ADMIN_PASSWORD_HASH` | 예 | `backend/scripts/set_admin_password.py` 결과 |
| `ADMIN_SESSION_SECRET` | 예 | 32자 이상 임의 문자열 |
| `EDGE_PROXY_SECRET` | 예 | 32자 이상. Worker Secret과 같은 값 |
| `PUBLICATION_POLICY_JSON` | 예 | `data/publication_policy.json` 전체 내용 |
| `ADMIN_USERNAME` | 아니요 | 기본값 `admin` |

`PORT`는 Railway가 넣는다. 나머지 운영 값은 `railway/Dockerfile`에 있다.

## 1. Bolt 7687 확인

`NEO4J_*` 세 값만 넣은 임시 서비스 `bolt-check`에 작은 이미지를 올린다.
로그가 `Neo4j Bolt check OK`면 통과다. 확인 뒤 서비스를 지운다.

```bash
railway up deploy/railway --path-as-root --service bolt-check
```

이 서비스에는 `RAILWAY_DOCKERFILE_PATH=probe/Dockerfile`도 필요하다.

## 2. 자원과 비용

- Hobby 이상. 이미지에 2.3 GB 가중치가 있어 Free/Trial의 이미지 4 GB, RAM 1 GB 한도를 넘는다.
- 서비스 한도: RAM 4 GB, 2 vCPU. Replica 1. 볼륨 없음(모델은 이미지에 포함).
- RAM은 GB당 월 $10이라 3 GB를 계속 켜 두면 월 약 $30이다. `sleepApplication`은 유휴 시
  서비스를 재운다. 깨우는 첫 요청은 502가 될 수 있다. 심사 기간에는 `false`로 바꾼다.
- Workspace Usage에서 hard limit을 정한다. 한도에 닿으면 서비스가 꺼진다.

## 3. Cloudflare

`frontend/wrangler.jsonc`의 `PORTFOLIO_CONTENT_API_URL`만 Railway 주소로 바꾼 뒤:

```bash
cd frontend
npx wrangler login
npx wrangler secret put EDGE_PROXY_SECRET
npm run cf:deploy
```

로컬 preview는 `.dev.vars.example`을 `.dev.vars`로 복사하고 `npm run cf:preview`를 실행한다.
