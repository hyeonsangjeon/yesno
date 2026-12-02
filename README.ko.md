# yesno

**코딩 에이전트를 위한 모바일 1탭 HITL(Human-in-the-Loop) 승인 게이트 & 실시간 YES/NO 투표 도구**

[![CI](https://github.com/hyeonsangjeon/yesno/actions/workflows/ci.yml/badge.svg)](https://github.com/hyeonsangjeon/yesno/actions/workflows/ci.yml)
[![Python 3.11 | 3.12](https://img.shields.io/badge/python-3.11%20%7C%203.12-blue.svg)](pyproject.toml)
[![Zero Runtime Deps](https://img.shields.io/badge/dependencies-zero%20(stdlib)-10b981.svg)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-slate.svg)](LICENSE)

[English](README.md) | **한국어**

![yesno 모바일 1탭 HITL 승인 게이트 데모](docs/assets/yesno-hitl-demo.gif)

Claude Code, Codex, MCP 에이전트가 위험한 셸 명령(`rm -rf`, `git push --force`, 프로덕션 배포)이나 파일 수정을 실행하기 직전에 스마트폰에서 **1탭으로 YES(승인) / NO(차단)** 할 수 있는 경량 게이트입니다. **외부 런타임 의존성 0개(순수 Python 표준 라이브러리)** 로 HTTP + SSE 실시간 푸시, ISO/IEC 18004 터미널 QR 코드, JSON-RPC 2.0 stdio MCP 서버, **Fail-Closed 타임아웃(기본 거절)**, 구조화 JSONL 감사 로그를 모두 제공합니다.

---

## 1분 빠른 시작 (`uvx` 또는 Docker)

### 방법 A — `uvx` 즉시 실행 (설치 없음 · 의존성 0개)

```bash
# 로컬 전용 (기본값: 127.0.0.1:8765 바인딩)
uvx --from git+https://github.com/hyeonsangjeon/yesno yesno serve

# LAN / Tailscale 스마트폰 QR 페어링 (명시적 옵트인)
uvx --from git+https://github.com/hyeonsangjeon/yesno yesno serve --host 0.0.0.0
```

터미널에 출력되는 QR 코드를 스마트폰 카메라로 스캔하면 즉시 페어링됩니다. 매 세션마다 192비트 암호학적 랜덤 토큰과 요청별 1회용 nonce가 자동 발급됩니다.

### 방법 B — Docker Compose 1줄 실행

```bash
docker compose up --build
# LAN / Tailscale 모바일 접속 시:
# YESNO_BIND_ADDR=0.0.0.0 YESNO_PUBLIC_URL=http://<LAN-OR-TAILSCALE-IP>:8765 docker compose up --build
```

---

## 3줄 에이전트 연동 설정

### Claude Code `PreToolUse` 훅 (`.claude/settings.json`)

```json
{
  "hooks": {
    "PreToolUse": [{ "matcher": "Bash|Edit|Write", "hooks": [{ "type": "command", "command": "yesno hook --timeout 60" }] }]
  }
}
```

- 표준 입력(stdin) JSON을 읽어 정확한 셸 명령어 또는 `Edit`/`Write` 통합 diff 미리보기를 모바일 카드로 전송합니다.
- 명시적 승인 시 종료 코드 **`0`**(순수 JSON stdout), 거절·타임아웃·토큰 오류·서버 미응답 시 종료 코드 **`2`** 로 **항상 Fail-Closed 차단**합니다.
- `--only-risky` 옵션을 주면 낮은 위험도 명령은 통과시키고 `medium`/`high`/`critical` 명령만 게이트합니다.

### 순수 표준 라이브러리 MCP 서버 (`yesno mcp`)

Claude Code, Codex, Cursor, GitHub Copilot CLI에서 `request_human_approval` 도구로 바로 연동됩니다.

```json
{
  "mcpServers": {
    "yesno": { "command": "uvx", "args": ["--from", "git+https://github.com/hyeonsangjeon/yesno", "yesno", "mcp"] }
  }
}
```

- `YESNO_URL`과 `YESNO_TOKEN`이 있으면 실행 중인 게이트에 연결하고, 없으면 로컬 내장 게이트(`127.0.0.1`)를 자동 기동합니다.
- 모든 배너와 QR 코드는 `stderr`로만 출력해 `stdout`은 100% 순수 JSON-RPC 2.0 스트림(NDJSON 및 `Content-Length` 프레이밍 모두 지원)을 유지합니다.
- 에이전트 스킬 호환을 위한 [`SKILL.md`](SKILL.md) 도 포함되어 있습니다.

### 셸 스크립트 1줄 승인 (`yesno ask`)

```bash
yesno ask --summary "프로덕션 DB 마이그레이션" "alembic upgrade head" && alembic upgrade head
```

---

## 보안 및 Fail-Closed 설계

| 항목 | 동작 방식 |
| :--- | :--- |
| **기본 바인딩** | `127.0.0.1` 루프백 전용 (`--host 0.0.0.0` 명시적 옵트인) |
| **세션 인증** | 192비트 암호학적 랜덤 토큰 (`Bearer` / `X-YesNo-Token` / `/g/<token>` 기반 `HttpOnly; SameSite=Strict` 쿠키) |
| **재전송(Replay) 방지** | 요청별 1회용 암호학적 nonce 검증; 중복 결정 시 `409 Conflict` |
| **타임아웃 처리** | 타임아웃·연결 끊김·잘못된 입력·서버 종료 시 **무조건 거절(DENY)** |
| **감사 로그** | Append-only JSONL (`.yesno/audit.jsonl`), 원본 토큰·nonce 미기록 (`yesno audit`로 조회) |
| **오프라인·HTTPS 호환 UI** | 외부 CDN 스크립트 0개, 엄격한 CSP(`default-src 'self'`), 상대 경로 SSE (LAN·Tailscale·터널 호환) |

---

## 실시간 YES/NO 투표 모드 (레거시 호환 유지)

기존 실시간 YES/NO 투표 기능도 서버 권한 원자적 카운트 증가, 외부 CDN 제거, 랜덤 관리자 초기화 토큰 적용으로 보안 강화하여 그대로 유지했습니다.

```bash
yesno poll --question "오늘 v1.0 배포할까요?"
# 기존 진입점 하위 호환:
python main.py --question "오늘 v1.0 배포할까요?"
# Docker Compose poll 프로필:
docker compose --profile poll up --build
```

---

## 개발 및 테스트

`uv`로 Python **3.11 / 3.12** 환경을 고정해 검증합니다.

```bash
uv run --python 3.12 ruff check .
uv run --python 3.12 pytest -v
```

## 라이선스

[MIT](LICENSE) © 2023–2026 Hyeon Sang Jeon
