# Docteur Kamal Mortada’s Dental Voice Assistant

Real-time dental reception voice demo using LiveKit and Gemini Live.
Anam can add an avatar when its face is ready. The demo handles one call
at a time for up to five minutes.

Copy .env.example to .env. Configure your LiveKit project, Gemini API key,
and a Gemini Live model available to that key. Use the same configuration for the API and worker.

```powershell
Copy-Item .env.example .env
uv sync --locked --python 3.13
uv run uvicorn dental_voice.api:app --host 127.0.0.1 --port 8020
```

Start the worker in a second terminal in the same folder.

```powershell
uv run python -m dental_voice.worker dev
```

Open http://127.0.0.1:8020 and start the voice call. For the new face,
configure ANAM_API_KEY and ANAM_AVATAR_ID, set AVATAR_ENABLED=true,
and restart both processes.

Edit dental_voice/presenter_prompt.py to add approved clinic information.
This demo provides reception information. It has no booking or patient-record
integration. Use fictional details for testing. Keep the demo local until
access and handling of patient information have been configured.
