@echo off
rem Instaluje srodowisko tts_env dla lektorow Chatterbox V3, Higgs TTS 3 i ZONOS3-Mini (transformers 5,
rem osobno od audio_env). Wymaga karty NVIDIA i narzedzia uv. Pobiera ok. 4 GB; modele sciagaja sie przy
rem pierwszym uzyciu do audio_models\hf (Chatterbox ok. 4 GB, ZONOS ok. 2,5 GB, Higgs ok. 10 GB).
rem Licencje: Chatterbox MIT, ZONOS3-Mini Apache-2.0, Higgs TTS 3 - tylko badania i uzytek niekomercyjny.
cd /d "%~dp0"
where uv >nul 2>nul || (echo Brak programu uv - zainstaluj: winget install astral-sh.uv & pause & exit /b 1)
uv venv tts_env --python 3.12 || (pause & exit /b 1)
uv pip install --system-certs --python tts_env\Scripts\python.exe --no-deps -r requirements-tts.lock --extra-index-url https://download.pytorch.org/whl/cu128 --index-strategy unsafe-best-match || (pause & exit /b 1)
tts_env\Scripts\python.exe -c "import chatterbox, transformers, torch; print('tts_env ok, CUDA:', torch.cuda.is_available())"
echo.
echo Gotowe.
pause
