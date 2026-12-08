# Motor de transcripción: migración a whisper.cpp

## Qué cambió
- El motor de transcripción ya no usa `faster-whisper` (CTranslate2).
- Ahora usa `whisper.cpp` vía `pywhispercpp`, lo que permite **reutilizar los
  modelos GGML de AnduinOS** (`/usr/share/anduinos-whisper-framework/models`).
- Cada transcripción se guarda como:
  - `{nombre}_transcript.md` — legible, con marcas de tiempo por oración y
    "texto continuo" (compatible con el flujo de Gemini).
  - `{nombre}_transcript.json` — datos estructurados (start/end/text) para la
    futura UI y para conversión programática.

## Rutas de modelos (orden de prioridad)
1. Config del usuario (`~/.config/sm_meeting_transcriber/config.json` → `models_path`).
2. Variable de entorno `SM_TRANSCRIBER_MODELS_PATH`.
3. `/usr/share/anduinos-whisper-framework/models/` (AnduinOS).
4. Fallback XDG: `~/.local/share/sm_meeting_transcriber/models/` (se crea si no existe).

## Cómo definir una ruta personalizada
```python
from transcribe.models import set_models_path
set_models_path("/ruta/a/mis/modelos")
