# 배포

Frontend는 Cloudflare Workers, Backend는 Hugging Face Docker Space(CPU Basic)다.

**미해결 차단 사유:** Space의 외부 연결은 80, 443, 8080 포트만 열린다. AuraDB의
Bolt는 7687만 응답하므로 지금 코드로는 Space에서 DB에 연결되지 않는다.

## Hugging Face Secrets

| 이름 | 필수 | 값 |
|---|---|---|
| `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD` | 예 | AuraDB 접속 정보 |
| `GEMINI_API_KEY` | 예 | Gemini 키 |
| `ADMIN_PASSWORD_HASH` | 예 | `backend/scripts/set_admin_password.py` 결과 |
| `ADMIN_SESSION_SECRET` | 예 | 32자 이상 임의 문자열 |
| `EDGE_PROXY_SECRET` | 예 | 32자 이상. Worker Secret과 같은 값 |
| `PUBLICATION_POLICY_JSON` | 예 | `data/publication_policy.json` 전체 내용 |
| `ADMIN_USERNAME` | 아니요 | 기본값 `admin` |

Space Variables(비밀 아님): `LLM_PROVIDER=gemini`, `LLM_MODEL=gemini-3.5-flash-lite`.
나머지 운영 값은 `huggingface/Dockerfile`에 있다. 정책 파일은 개인 항목 이름을
담고 있어 공개 저장소 대신 Secret으로 넣는다.

## 명령

```bash
deploy/huggingface/build.sh   # 추적 중인 실행 파일만 dist/space로 복사
backend/.venv/bin/hf upload OWNER/SPACE dist/space . --repo-type space
```

`frontend/wrangler.jsonc`의 `PORTFOLIO_CONTENT_API_URL`을 Space 주소로 바꾼 뒤:

```bash
cd frontend
npx wrangler login
npx wrangler secret put EDGE_PROXY_SECRET
npm run cf:deploy
```

로컬 preview는 `.dev.vars.example`을 `.dev.vars`로 복사하고 `npm run cf:preview`를 실행한다.
