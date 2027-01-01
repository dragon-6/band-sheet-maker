#!/bin/bash
cd "$(dirname "$0")"

if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "ffmpeg가 없어요. 터미널에서 먼저 설치해주세요:  brew install ffmpeg"
  read -p "엔터를 누르면 닫혀요"
  exit 1
fi

if [ ! -d .venv ]; then
  echo "처음 실행이라 필요한 프로그램을 설치해요 (몇 분 걸려요)..."
  python3 -m venv .venv || exit 1
  .venv/bin/pip install --upgrade pip
  .venv/bin/pip install -r requirements.txt || exit 1
fi

echo "밴드 악보 메이커를 켜요. 브라우저가 자동으로 열려요."
echo "끄려면 이 창에서 Ctrl+C 를 누르세요."
.venv/bin/python app.py
