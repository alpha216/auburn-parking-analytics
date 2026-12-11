# 크롤러(start.py) 컨테이너화 설계

작성일: 2026-12-11 · 크기: 작은 변경

## 목적
`server/run.sh`(nohup + pkill) 대신 Docker로 띄워서, 프로세스가 항상 하나만 돌고 죽으면 자동으로 다시 뜨게 한다. 2026-12-10에 root로 띄운 프로세스와 일반 사용자로 띄운 프로세스가 함께 돌면서 하나가 멈춘 사고가 계기다.

## 목표 / 하지 않을 것
- 목표: 크롤러 한 개, 자동 재시작, 재부팅 후 자동 시작, DB가 재시작되면 크롤러도 자동으로 회복
- 하지 않을 것: Minsungsichi 봇 컨테이너화(3단계), 크롤러 로직 변경, 이미지 레지스트리
- 실패로 보는 경우: 자정 git push가 조용히 실패하는 것, `data/`·`.git`에 root 소유 파일이 생기는 것

## 검토한 방법
- **A. 이미지에는 Python과 패키지만 넣고 저장소 폴더를 통째로 연결** ← 선택
  - 코드를 고친 뒤 `restart`만 하면 반영된다.
  - 어차피 `.git`·`data/` 때문에 저장소를 연결해야 하므로 가장 자연스럽다.
- B. 코드를 이미지에 넣고 `data/`, `heatmaps/`, `.git`만 따로 연결
  - 코드를 고칠 때마다 다시 빌드해야 하고, git 작업 구성이 어색해진다.
- (제외) Dockerfile 없이 `python` 이미지에서 시작할 때마다 `pip install`: 시작이 느리고 네트워크 상태에 좌우된다.

## 설계
- **Dockerfile** (저장소 루트, 내 판단): `python:3.12-slim`(arm64) + `apt install git` + `pip install -r server/requirements.txt`. 코드는 이미지에 복사하지 않는다.
- **compose 서비스** `crawler`를 `~/parking-docker/compose.yaml`에 추가한다.
  - `build.context: /home/ubuntu/auburn-parking-analytics`
  - 저장소를 `/app`에 연결하고, `command: python -u server/start.py`로 실행한다.
  - `user: "1001:1001"`, `restart: unless-stopped`
  - `depends_on: postgres-db (service_healthy)`
  - `env_file`: 저장소의 `.env`와 `~/parking-docker/crawler.env`(토큰, chmod 600)
  - `environment`: `DB_HOST=postgres-db`, `DB_PORT=5432`, `HOME=/tmp`
    - `load_dotenv()`는 이미 있는 환경변수를 덮어쓰지 않으므로 compose 값이 우선한다.
  - 로그 크기 제한: json-file, `max-size` 10m, `max-file` 3
- **git 인증** (사용자 결정): 이 저장소에만 쓸 수 있는 fine-grained 토큰(Contents: Read and write)을 쓴다.
  - 토큰은 `GH_TOKEN`으로 넘긴다.
  - `GIT_CONFIG_COUNT`/`GIT_CONFIG_KEY_n`/`GIT_CONFIG_VALUE_n`으로 다음을 설정한다.
    - `user.name`, `user.email`
    - `safe.directory=/app`
    - 토큰을 돌려주는 credential helper
  - 호스트의 `~/.gitconfig`와 `gh` 토큰은 연결하지 않는다.
- **DB 재연결**: 루프를 돌 때마다 DB 연결이 살아 있는지 확인(`SELECT 1` 또는 `conn.closed`)하고, 끊겼으면 `sys.exit(1)`로 종료한다. 다시 띄우는 일은 재시작 정책이 맡는다. 재연결 코드를 따로 짜지 않는다.

## 전환 순서
1. `data/`, `heatmaps/`에 남은 root 소유 파일을 `chown -R ubuntu:ubuntu`로 바꾼다. 지금 `data/week_2026_33~43.csv`가 root 소유다.
2. 토큰을 발급하고 `crawler.env`에 넣는다. 이 단계는 사용자가 한다.
3. 이미지를 빌드한다.
4. 한 번만 실행하는 컨테이너로 `git push --dry-run`을 해서 인증을 확인한다.
5. nohup 프로세스를 끄고 `docker compose up -d crawler`로 띄운다.
   - 자정(US/Central) 근처는 피한다.
6. 로그를 확인한다. "Connected to PostgreSQL!"이 나오고 첫 크롤이 성공해야 한다.
7. `run.sh`는 다시 실행되지 않도록 docker 명령 안내만 남긴다.

## 구현하면서 정할 것
- DB 연결 확인을 정확히 어디서 어떻게 할지
- 크롤러용 healthcheck를 넣을지 (선택)
