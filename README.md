# 🎛 밴드 악보 메이커

노래 파일(mp3 / mp4 / wav)을 넣으면 **드럼 · 베이스 · 보컬 · 기타 · 피아노 · 그 외 악기**로 나눠주고,
나중에는 각 악기 파트에서 악보까지 뽑아주는 프로그램이에요.

모든 처리는 **내 컴퓨터에서** 돌아가요. 서버 비용이 들지 않고, 노래 파일이 밖으로 나가지 않아요.

## 지금 되는 것 (1단계)

- 노래를 넣으면 AI(Demucs `htdemucs_6s` 모델)가 6개 파트로 분리
- 파트별로 끄기 🔇 / 이 악기만 듣기 🎧 / 볼륨 조절
- 파형을 클릭하면 그 위치로 이동, 드래그하면 구간 선택 → 구간 반복
- 지금 켜져 있는 파트만 섞어서 선택 구간을 WAV로 저장 (예: 드럼만 켜고 저장)
- 파트별 mp3 다운로드
- 분리한 노래는 목록에 남아서 다시 열 수 있어요

## 설치 (맥 기준, 처음 한 번만)

1. **Homebrew**가 없다면 https://brew.sh 의 안내대로 설치
2. 터미널에서 ffmpeg와 파이썬 설치
   ```bash
   brew install ffmpeg python@3.12
   ```
3. 이 폴더의 `start.command`를 더블클릭
   - 처음 실행할 때 필요한 패키지(PyTorch 등 용량이 큰 것 포함)를 설치해서 몇 분 걸려요
   - "확인되지 않은 개발자" 경고가 뜨면: 파일을 우클릭 → 열기

터미널에서 직접 실행해도 돼요.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python app.py
```

브라우저에서 http://localhost:8000 이 자동으로 열려요.

## 처음 분리할 때 알아둘 것

- 첫 분리 때 AI 모델 파일을 인터넷에서 한 번 내려받아요.
- 맥 CPU로 4분짜리 노래를 분리하면 보통 몇 분 정도 걸려요 (컴퓨터 성능에 따라 달라요).
- 피아노 파트는 다른 파트보다 분리 품질이 낮을 수 있어요. 분리가 덜 된 소리는 "그 외"로 들어가요.

## 설정 (환경 변수)

| 이름 | 기본값 | 설명 |
|---|---|---|
| `DEMUCS_MODEL` | `htdemucs_6s` | 4파트만 필요하면 `htdemucs_ft`(더 정확, 더 느림) 또는 `htdemucs` |
| `DEMUCS_DEVICE` | `cpu` | 애플 실리콘 맥은 `mps`도 시도해볼 수 있어요 (실험적) |
| `PORT` | `8000` | 웹 주소 포트 |
| `SEPARATOR` | `demucs` | `test`로 두면 AI 없이 필터로 흉내만 내요 (화면 개발용) |

예: `DEMUCS_DEVICE=mps .venv/bin/python app.py`

## 폴더 구조

```
app.py          웹 서버 (FastAPI). 업로드 / 작업 상태 / 파일 제공
separator.py    악기 분리 (Demucs 실행, 테스트용 분리기)
web/            화면 (index.html, app.js, style.css)
jobs/           분리 결과가 저장되는 곳 (git에는 안 올라가요)
legacy/         이전에 만든 HTML 드럼 악보 실험 (악보 그리기 코드 재사용 예정)
docs/ROADMAP.md 앞으로 만들 단계
```

## AI 없이 화면만 개발할 때

```bash
pip install -r requirements-dev.txt
SEPARATOR=test python3 app.py
```
