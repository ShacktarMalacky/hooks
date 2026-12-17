# hooks

Automatizaciones ligeras basadas en GitHub Actions.

## Slack → GitHub issues

Cada 15 minutos, [.github/workflows/slack-to-issues.yml](.github/workflows/slack-to-issues.yml)
lee los mensajes nuevos de un canal de Slack (`#general`) y crea un issue por
mensaje en este repositorio, etiquetado con `slack`.

### Cómo funciona

- El script [`scripts/slack_to_issues.py`](scripts/slack_to_issues.py) consulta
  `conversations.history` desde el último checkpoint (`.slack-state/checkpoint.json`).
- Solo crea issues para mensajes de personas (ignora bots, edits, joins e hilos).
- Al crear un issue, reacciona con ✅ al mensaje y responde en el hilo con el enlace.
- **Ciclo bidireccional**: las respuestas del hilo de Slack se copian como comentarios
  del issue, y los comentarios nuevos del issue se envían al hilo de Slack. Los
  comentarios del bot se filtran en ambas direcciones para evitar bucles.
- **Comandos desde Slack**: un mensaje con `cierra #12` cierra ese issue y `reabre #12`
  lo reabre (también valen `close`/`reopen`), confirmando el resultado en el hilo.
  Por seguridad, se ignoran salvo que el usuario esté incluido en la variable de repo
  `SLACK_COMMAND_USER_IDS` (IDs de Slack separados por comas); vacía, los comandos
  quedan desactivados. Los mensajes ordinarios del canal siguen procesándose.
- **Anti-duplicados por similitud**: si el mensaje se parece (>80% por defecto,
  `DEDUP_THRESHOLD`) al título de un issue abierto, se comenta en ese issue en
  lugar de crear uno nuevo.
- **Auto-etiquetado por reglas** (sin IA): el texto se clasifica con reglas simples
  y crea las etiquetas que falten: `bug`, `mejora`, `pregunta`, `prioridad:alta`.
- **Auto-cierre de inactivos**: los issues creados por el bot sin actividad desde
  hace 30 dias (`STALE_DAYS`) reciben un aviso y se cierran 7 dias después
  (`STALE_CLOSE_DAYS`) si nadie responde.
- Deduplica tres veces: ventana del checkpoint, marcador oculto
  `[slack-ts:<ts>]` buscado contra los issues existentes, y el checkpoint solo
  se avanza cuando los mensajes ya se procesaron.
- El checkpoint y el estado de sincronización de hilos se escriben de forma
  atómica y se cometen juntos únicamente cuando cambian; si falla el guardado,
  el reintento recupera los issues por su marcador antes de avanzar el cursor.
- El historial de Slack, las respuestas de hilos, los comentarios de GitHub y
  las listas de issues se recorren página por página.
- Si `KEYWORDS` está definido (separado por comas), solo los mensajes que
  contengan todas las palabras crean issues.

### Puesta en marcha (una vez)

1. Crea una Slack App en https://api.slack.com/apps → *From scratch*.
2. En **OAuth & Permissions**, añade los *bot token scopes* `channels:history`,
   `chat:write` y `reactions:write` (y `users:read` para mostrar nombres de
   autor; sin él se usa el ID).
3. Instala la app en el workspace e invítala al canal: escribe
   `/invite @<tu-app>` en `#general`.
4. Guarda el token como secret del repo (empieza por `xoxb-…`):

   ```bash
   gh secret set SLACK_BOT_TOKEN --repo ShacktarMalacky/hooks
   ```

5. (Opcional) Si quieres habilitar comandos de cierre/reapertura, crea la variable
   del repositorio `SLACK_COMMAND_USER_IDS` con los IDs de Slack autorizados
   (p. ej. `U012ABCDEF,U045GHIJKL`). Sin esa variable, nadie puede ejecutar comandos.
6. Ejecuta el workflow manualmente para probar: pestaña *Actions* →
   *Slack to GitHub issues* → *Run workflow*.

Mientras el secret no exista, el workflow termina sin error ni efecto.

### Variables de configuración (en el workflow)

| Variable | Valor actual |
|---|---|
| `SLACK_CHANNEL_ID` | `C0AV06CL03G` (`#general`) |
| `SLACK_CHANNEL_NAME` | `general` |
| `ISSUE_LABELS` | `slack` |
| `KEYWORDS` | vacío (todos los mensajes) |
| `DEDUP_THRESHOLD` | `0.8` (similitud título) |
| `STALE_DAYS` / `STALE_CLOSE_DAYS` | `30` / `7` (`STALE_DAYS=0` lo desactiva) |
| `THREADS_FILE` | `.slack-state/threads.json` (mapa issue ↔ hilo) |

Si algún efecto secundario de Slack falla (por ejemplo, falta un scope), el
issue ya creado no se pierde: el script registra un aviso y continúa.

## Digest semanal en Slack

Los lunes a las 09:00 UTC, [`.github/workflows/weekly-digest.yml`](.github/workflows/weekly-digest.yml)
publica en `#general` un resumen de la semana: issues abiertos y cerrados,
etiquetas más activas y total pendiente. Configurable con `DIGEST_WINDOW_DAYS`;
se puede lanzar a mano desde *Actions*.

## Anti-spam

El bot de Slack limita por defecto a 5 issues por usuario y hora
(`SPAM_MAX_PER_HOUR`, 0 lo desactiva). Al superar el límite, responde en el
hilo y no crea el issue.

## Utilidades

[`scripts/setup_labels.py`](scripts/setup_labels.py) crea las etiquetas
estándar (`slack`, `notion`, `bug`, `mejora`, `pregunta`, `prioridad:alta`)
si no existen, con colores y descripciones. Se ejecuta desde Actions
(Workflow "Utilities", con casillas para elegir qué correr) o a mano con
`GITHUB_TOKEN`/`GITHUB_REPOSITORY` en el entorno.

[`scripts/healthcheck.py`](scripts/healthcheck.py) diagnostica la instalación:
validez del token de GitHub, del token de Slack (`auth.test`), del token de
Notion (`users/me`) y presencia de las etiquetas estándar. Escribe el informe
también en el resumen del run de Actions (`$GITHUB_STEP_SUMMARY`).

## Notion → GitHub issues

Cada 30 minutos, [.github/workflows/notion-to-issues.yml](.github/workflows/notion-to-issues.yml)
sincroniza una base de datos de Notion con los issues del repo (todo gratis:
el repo es público, así que Actions es ilimitado, y el token interno de Notion
es gratuito).

### Cómo funciona

- Una fila nueva con estado "Reportar" se convierte en un issue (etiqueta
  `notion`), con un marcador oculto `[notion-row:<id>]` para deduplicar.
- La fila pasa a estado "En GitHub" y guarda la URL del issue en su propiedad
  `Issue`, lo que además evita recrearlo nunca. Si la creación del issue tuvo éxito
  pero falló la actualización de Notion, el reintento encuentra el marcador y repara
  el enlace y el estado sin crear un duplicado.
- Antes de crear issues, el flujo comprueba y crea las etiquetas configuradas que falten.
- Cuando el issue se cierra en GitHub, la fila pasa a estado "Hecho" en la
  siguiente ejecución.

### Puesta en marcha (una vez)

1. Crea un token de Notion interno: https://www.notion.so/profile/integrations
   (Crear integración → copiar el *Internal Integration Secret*).
2. En la base de datos de Notion: `···` → *Connections* → conectar tu integración.
3. Guarda el token como secret del repo: `gh secret set NOTION_TOKEN --repo ShacktarMalacky/hooks`
   (o *Settings → Secrets and variables → Actions*).
4. Crea una base de datos titulada **Bugs** con una propiedad de estado
   "Estado" y una de texto "Issue".
5. Ejecuta el workflow manualmente para probar.

Mientras no exista el secret, el workflow termina sin hacer cambios. Los workflows programados solo podrán sincronizar datos de Slack o Notion después de configurar y probar los secrets requeridos.

### Configuración (en el workflow)

| Variable | Valor actual |
|---|---|
| `NOTION_DATABASE_TITLE` | `Bugs` |
| `NOTION_STATUS_PROP` | `Estado` |
| `NOTION_STATUS_NEW` / `TRIAGE` / `DONE` | `Reportar` / `En GitHub` / `Hecho` |
| `NOTION_ISSUE_PROP` | `Issue` |
| `ISSUE_LABELS` | `notion` |

## CI

GitHub Actions valida la sintaxis de `scripts/` y `tests/` y ejecuta la suite `unittest` en cada push/PR a `master`. Esta prueba no requiere tokens de Slack, Notion ni GitHub.

## Desarrollo

```bash
python -m unittest discover -s tests -v
```
