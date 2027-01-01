# 모델 숫자 출처와 라이선스

## adtof_frame_rnn.npz
- ADTOF Frame_RNN 드럼 채보 모델의 가중치.
- 원본: M. Zehren, M. Alunno, P. Bientinesi, "ADTOF: A large dataset of non-synthetic music for automatic
  drum transcription", ISMIR 2021 / "High-Quality and Reproducible Automatic Drum Transcription from
  Crowdsourced Data", Signals 2023. https://github.com/MZehren/ADTOF
- PyTorch 변환본 ADTOF-pytorch(https://github.com/xavriley/ADTOF-pytorch)의 가중치를 NumPy 배열로 옮긴 것.
- 라이선스: Creative Commons Attribution-NonCommercial-ShareAlike 4.0 (CC BY-NC-SA 4.0) — 비상업적 이용만 가능.

## refine_models.json
- 하이햇(닫힘/열림/페달)과 심벌(크래시/라이드) 분류용 작은 그레이디언트 부스팅 트리.
- MDB Drums 데이터셋(C. Southall et al., ISMIR 2017, https://github.com/CarlSouthall/MDBDrums)으로 학습.
- MDB Drums 라이선스(CC BY-NC-SA 4.0)를 따라 이 파일도 비상업적 이용만 가능.
