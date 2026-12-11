# 크롤러 컨테이너화 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `server/start.py`를 nohup 대신 `~/parking-docker` compose의 `crawler` 컨테이너로 돌린다. 항상 하나만 돌고, 죽거나 재부팅되거나 DB가 재시작돼도 스스로 회복하게 한다.

**Architecture:** 이미지에는 Python, git, 패키지만 넣는다. 저장소 폴더는 `/app`에 bind mount한다. 컨테이너는 UID 1001으로 돌고, DB에는 compose 내부 네트워크의 `postgres-db`로 접속한다. DB 연결이 끊기면 프로세스가 종료하고, Docker 재시작 정책이 다시 띄운다.

**Tech Stack:** Docker Compose, python:3.12-slim (arm64), psycopg2, git, Python 표준 라이브러리 unittest

**Spec:** `docs/superpowers/specs/2026-12-11-crawler-container-design.md`

## Global Constraints

- 저장소 경로: `/home/ubuntu/auburn-parking-analytics`
- compose 경로: `/home/ubuntu/parking-docker/compose.yaml` (프로젝트 이름 `parking`)
- 컨테이너 실행 계정: `user: "1001:1001"`
- 재시작 정책: `restart: unless-stopped`
- 컨테이너 안 DB 접속: `DB_HOST=postgres-db`, `DB_PORT=5432`
  - 저장소 `.env`의 `DB_HOST=localhost`는 바꾸지 않는다.
- 토큰 파일: `/home/ubuntu/parking-docker/crawler.env`, 권한 600, 변수 이름 `GH_TOKEN`
- 로그: json-file, `max-size: 10m`, `max-file: "3"`
- 브랜치: **main에서 작업한다.**
  - 크롤러가 이 checkout에서 자정마다 `git push`를 하기 때문에 다른 브랜치로 바꾸면 안 된다.
  - 여기서 만든 커밋은 다음 자정 push 때 함께 올라간다.
- 테스트 실행: `cd server && ../venv/bin/python -m unittest test_db_alive -v`
  - pytest는 설치하지 않는다.
- 전환 작업은 자정(US/Central)과 겹치지 않게 한다. 자정은 UTC 05:00~06:30 사이다.

## Review Focus

1. **트랜잭션이 aborted 상태인 연결:** `add_data`는 예외를 삼키고 rollback하지 않는다. 그래서 연결은 살아 있지만 모든 쿼리가 실패하는 상태가 생길 수 있다. `is_alive()`는 이 경우 False를 돌려줘서 재시작으로 회복해야 한다. (Task 2 테스트)
2. **`SELECT 1` 뒤 idle-in-transaction:** autocommit이 꺼져 있어서 확인 쿼리가 트랜잭션을 열어 둔다. `is_alive()`는 끝에 rollback해야 한다. (Task 2 테스트)
3. **compose의 `$` 치환:** credential helper 안의 `$GH_TOKEN`은 compose에서 `$$GH_TOKEN`으로 써야 한다. 그렇지 않으면 빈 값으로 바뀐다. (Task 4의 push dry-run으로 확인)
4. **root 소유 파일:** UID 1001 컨테이너는 root 소유 파일을 덮어쓰지 못한다. (Task 1에서 정리하고, Task 4에서 쓰기 테스트)
5. **자정 작업 중복:** 전환하는 동안 nohup 프로세스와 컨테이너가 같이 돌면 자정 작업이 두 번 실행된다. (Task 5에서 nohup을 먼저 끄고 확인)

---

### Task 1: root 소유 CSV 정리

**Files:** 없음 (파일 권한만 바꿈)

- [ ] **Step 1: 대상 확인**

  Run: `find ~/auburn-parking-analytics -path '*/venv' -prune -o -not -user ubuntu -print`
  Expected: `data/week_2026_33.csv` ~ `week_2026_44.csv` 12개만 나온다.

- [ ] **Step 2: 소유자 변경 (sudo 필요)**

  Run: `sudo chown ubuntu:ubuntu ~/auburn-parking-analytics/data/week_2026_*.csv`

- [ ] **Step 3: 확인**

  Step 1의 명령을 다시 실행한다.
  Expected: 아무것도 나오지 않는다.

  이 시점부터는 지금 도는 nohup 크롤러도 오늘 자정 CSV 내보내기에 성공한다.

### Task 2: DB 연결 확인과 연결이 끊겼을 때 종료

**Files:**
- Modify: `server/db.py` (`DB` 클래스에 메서드 추가)
- Modify: `server/start.py` (`main()` 루프 맨 앞)
- Create: `server/test_db_alive.py`

**Interfaces:**
- Produces:
  - `DB.is_alive(self) -> bool`
  - `start.ensure_db_alive(db) -> None`: 연결이 끊겼으면 메시지를 출력하고 `sys.exit(1)`

- [ ] **Step 1: 실패하는 테스트 작성** (`server/test_db_alive.py`, unittest)

  `DB.__new__(DB)`로 실제 연결 없이 인스턴스를 만들고, `conn`에 `unittest.mock.MagicMock`을 넣는다.

  - `test_alive_when_select_succeeds`
    - 조건: `conn.closed = 0`
    - 기대: `is_alive()`가 True이고, `conn.rollback`이 1번 호출된다.
  - `test_dead_when_closed`
    - 조건: `conn.closed = 1`
    - 기대: `is_alive()`가 False이고, `conn.cursor`는 호출되지 않는다.
  - `test_dead_when_query_raises_operational_error`
    - 조건: `conn.cursor.return_value.execute.side_effect = psycopg2.OperationalError()`
    - 기대: False
  - `test_dead_when_transaction_aborted`
    - 조건: `execute.side_effect = psycopg2.errors.InFailedSqlTransaction()`
    - 기대: False
  - `test_ensure_db_alive_exits_1`
    - 조건: `is_alive`가 False인 가짜 db
    - 기대: `start.ensure_db_alive(db)`가 `SystemExit`을 일으키고 `code == 1`이다.
  - `test_ensure_db_alive_passes`
    - 조건: `is_alive`가 True인 가짜 db
    - 기대: 예외가 나지 않는다.

  `start`를 import하면 `os.chdir`와 `load_dotenv`가 실행되는데, 테스트에는 문제가 없다.

- [ ] **Step 2: 실패 확인**

  Run: `cd server && ../venv/bin/python -m unittest test_db_alive -v`
  Expected: `AttributeError: ... has no attribute 'is_alive'` / `'ensure_db_alive'`

- [ ] **Step 3: 구현**

  - `is_alive`
    - `conn.closed`가 0이 아니면 False를 돌려준다.
    - 아니면 `SELECT 1`을 실행하고, 커서를 닫고, `conn.rollback()`한 뒤 True를 돌려준다.
    - 이 과정에서 어떤 `Exception`이든 나면 False를 돌려준다.
  - `ensure_db_alive`
    - `"❌ Database connection lost; exiting so Docker restarts the crawler."`를 출력한다.
    - `sys.exit(1)`로 종료한다.
  - `main()`의 `while True:` 바로 안쪽 첫 줄에서 `ensure_db_alive(db)`를 호출한다.

- [ ] **Step 4: 통과 확인** (Step 2와 같은 명령)

  Expected: 6개 모두 OK

- [ ] **Step 5: 커밋**

  ```bash
  git add server/db.py server/start.py server/test_db_alive.py
  git commit -m "Exit crawler when the DB connection is lost so the supervisor restarts it"
  ```

### Task 3: Dockerfile

**Files:**
- Create: `Dockerfile` (저장소 루트)
- Create: `.dockerignore`

- [ ] **Step 1: `.dockerignore` 작성**

  빌드에 필요한 파일만 보내는 허용 목록 방식으로 쓴다. 이렇게 하면 `.env`, venv, `.git`이 빌드 컨텍스트에 들어가지 않는다.

  ```
  *
  !server/requirements.txt
  ```

- [ ] **Step 2: `Dockerfile` 작성**

  설계 문서와 대화에서 확정한 형태를 그대로 쓴다.
  - 베이스: `python:3.12-slim`
  - `apt-get install -y --no-install-recommends git` 후 apt 목록 삭제
  - `COPY server/requirements.txt /tmp/` 후 `pip install --no-cache-dir -r /tmp/requirements.txt`
  - `WORKDIR /app`
  - `CMD ["python", "-u", "server/start.py"]`

- [ ] **Step 3: 빌드와 확인**

  Run:
  ```bash
  docker build -t parking-crawler:dev ~/auburn-parking-analytics
  docker run --rm parking-crawler:dev python -c "import psycopg2, boto3, pytz, dotenv, numpy, requests; print('ok')"
  docker run --rm parking-crawler:dev git --version
  ```
  Expected:
  - 빌드 컨텍스트가 수 KB 수준이다.
  - `ok`가 출력된다.
  - git 버전이 출력된다.

- [ ] **Step 4: 커밋**

  ```bash
  git add Dockerfile .dockerignore
  git commit -m "Add Dockerfile for the crawler runtime"
  ```

### Task 4: compose 서비스와 git 인증

**Files:**
- Modify: `/home/ubuntu/parking-docker/compose.yaml`
  - `crawler` 서비스를 추가한다.
  - 맨 위의 "Next step (stage 2)" 주석을 지운다.
- Create: `/home/ubuntu/parking-docker/crawler.env` (`GH_TOKEN=...`, 권한 600)

**Interfaces:**
- Consumes: Task 3의 Dockerfile, Task 2의 종료 동작

- [ ] **Step 1: 토큰 준비 (사용자)**

  GitHub에서 fine-grained token을 발급한다.
  - Repository: `alpha216/auburn-parking-analytics`만 선택
  - 권한: Contents Read and write
  - 만료: 사용자가 정함

  발급한 토큰을 `crawler.env`에 넣고 `chmod 600`한다. 토큰이 없으면 여기서 멈춘다.

- [ ] **Step 2: `crawler` 서비스 작성**

  다음 값을 넣는다.
  - `build.context: /home/ubuntu/auburn-parking-analytics`
  - `image: parking-crawler`, `container_name: parking-crawler`
  - `user: "1001:1001"`
  - `volumes: /home/ubuntu/auburn-parking-analytics:/app`
  - `env_file`: `/home/ubuntu/auburn-parking-analytics/.env`, `crawler.env`
  - `depends_on: postgres-db: condition: service_healthy`
  - `restart: unless-stopped`
  - `logging`: Global Constraints의 값

  `environment`에는 다음을 넣는다.
  - `DB_HOST=postgres-db`, `DB_PORT=5432`
  - `HOME=/tmp`, `TZ=America/Chicago`
  - `GIT_CONFIG_COUNT=4`와 다음 4쌍:
    - `user.name` = 호스트 `git config --global user.name` 값
    - `user.email` = 호스트 `git config --global user.email` 값
    - `safe.directory` = `/app`
    - `credential.helper` = `!f() { echo username=x-access-token; echo "password=$$GH_TOKEN"; }; f`

  `$$`는 Review Focus 3번 때문이다.

- [ ] **Step 3: 설정 검증**

  Run: `cd ~/parking-docker && docker compose config crawler`
  Expected:
  - 오류가 없다.
  - `credential.helper` 값에 `$GH_TOKEN`이 그대로 남아 있다. 빈 값으로 바뀌지 않았다.
  - `DB_HOST: postgres-db`

- [ ] **Step 4: 한 번만 실행하는 컨테이너로 연동 확인**

  아직 상시 실행은 하지 않는다. 각 명령은 `docker compose run --rm crawler <cmd>`로 실행한다.

  - DB: `python -c "import sys; sys.path.insert(0,'server'); from db import DB; d=DB(); assert d.test_connection() and d.is_alive()"`
    - Expected: `Connected to PostgreSQL!`, 종료 코드 0
  - git: `git push --dry-run`
    - Expected: 인증 오류가 없다. `Everything up-to-date` 또는 push할 범위가 출력된다.
  - 파일 쓰기: `sh -c 'touch data/.w && rm data/.w && touch heatmaps/.w && rm heatmaps/.w && echo writable'`
    - Expected: `writable`

- [ ] **Step 5: 기록**

  `~/parking-docker`는 git 저장소가 아니므로 커밋은 없다. 변경 내용을 `~/parking-docker/progress.md`에 한 줄 적는다.

### Task 5: 전환과 마무리

**Files:**
- Modify: `server/run.sh`
  - 프로세스를 띄우는 대신 docker 명령 안내를 출력하고 `exit 1`한다.
- Modify: `/home/ubuntu/server-docker-review.md`
  - 2번 섹션에 완료 표시를 하고 날짜를 적는다.
  - 크롤러 재연결 메모를 해결됨으로 바꾼다.

- [ ] **Step 1: 시간 확인**

  Run: `TZ=America/Chicago date`
  Expected: 23:30~00:30 사이가 아니다.

- [ ] **Step 2: nohup 크롤러 종료**

  Run: `pkill -f 'python -u start.py'; sleep 2; pgrep -af start.py`
  Expected: 아무것도 나오지 않는다. 남은 프로세스가 root 소유면 `sudo kill`이 필요하다.

- [ ] **Step 3: 컨테이너 기동**

  Run: `cd ~/parking-docker && docker compose up -d crawler && docker compose logs --tail 30 crawler`
  Expected: `Connected to PostgreSQL!`, `Scheduler started.`, 첫 크롤 저장 로그

- [ ] **Step 4: 다음 5분 크롤이 DB에 들어갔는지 확인**

  Run: `docker exec postgres-db psql -U postgres -d <DB_NAME> -c "select max(timestamp) from parking_data"`
  Expected: 방금 지난 5분 경계 시각이 나온다.

- [ ] **Step 5: DB 재시작 회복 테스트**

  Run: `docker compose restart postgres-db`
  60초 뒤 `docker compose ps crawler`와 `docker compose logs --tail 20 crawler`를 확인한다.
  Expected:
  - "Database connection lost" 다음에 "Connected to PostgreSQL!"이 다시 나온다.
  - 컨테이너 상태가 Up이다.

- [ ] **Step 6: run.sh 교체와 문서 갱신**

  `run.sh`는 다음 두 줄을 출력하고 `exit 1`한다.
  - `cd ~/parking-docker && docker compose up -d crawler`
  - `docker compose logs -f crawler`

  `server-docker-review.md`도 위 Files 항목대로 고친다.

- [ ] **Step 7: 커밋** (저장소 변경만)

  ```bash
  git add server/run.sh docs/superpowers
  git commit -m "Run crawler via docker compose; retire nohup run.sh"
  ```

- [ ] **Step 8: 다음 날 확인 (자정 이후)**

  `docker compose logs crawler | grep -E "Exported|Git commit and push|R2 upload"`
  Expected:
  - 세 단계가 모두 성공한다.
  - GitHub에 `Daily data export - <날짜>` 커밋이 올라가 있다.
  - 이 커밋에 45주 이후 CSV가 포함된다.
