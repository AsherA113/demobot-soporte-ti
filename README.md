# DemoBot · Soporte TI por Telegram

Demo en Python para orientar usuarios, resumir PDF con texto y registrar
incidentes de soporte TI desde Telegram. DemoBot usa OpenRouter para interpretar
la solicitud, verifica cada ticket en Google Sheets y avisa por SMTP cuando el
caso requiere escalamiento a una persona.

La demo se probó con un ticket ficticio, un correo de escalamiento y un resumen
de PDF en Telegram. El proceso corre como un único worker y guarda su estado en
SQLite. Las pruebas locales usan integraciones simuladas.

```bash
python -m unittest discover -s tests -v
```

## 1. Qué conserva del robot original

| Regla de Saturn | Comportamiento en Python |
| --- | --- |
| Texto o PDF de hasta 10 MB | Se conserva; el límite también se verifica durante la descarga. |
| Texto de Telegram hasta 5 000 caracteres | Se conserva. |
| Extraer hasta 12 000 caracteres del PDF | Se conserva; se informa cuando la lectura es parcial. |
| PDF escaneado sin texto | Solicita un PDF con texto seleccionable; no inventa contenido ni crea un ticket. |
| IA con acciones `ninguna`, `crear_ticket`, `escalar` | Se conserva con validación de JSON y de campos. |
| Una consulta o un resumen no crea ticket | Se conserva. |
| Solicitar ticket y aportar problema/equipo | La IA evalúa si hay datos suficientes; el programa exige autorización en el mensaje. |
| Atención humana o incidente crítico | Se propone escalamiento con prioridad alta. |
| Identificador `TG-chat_id-message_id` | Se conserva, incluidos los chats con ID negativo. |
| Verificar Sheets antes y después de escribir | Se conserva. |
| Mismo evento sin fila ni correo duplicados | Se conserva con registro local de pasos y reconciliación de escrituras. |
| Prioridad alta o acción `escalar` | Envía aviso SMTP después de verificar el ticket. |
| Cada mensaje es independiente | Se conserva; el registro técnico local no es memoria de conversación. |
| Manejo de errores | Reintentos limitados o revisión manual si el resultado externo es incierto. |

El respaldo de referencia es `DemoBot_Telegram_IA_validado_2026-11-03.json`,
versión 2. No se incluye en el ZIP para evitar distribuir referencias privadas.
Se migró su prompt y sus reglas; los identificadores de credencial de Saturn
no son claves reutilizables en este programa.

## 2. Qué necesitas

- Windows con Python 3.11 o posterior e internet. Probado aquí con Python 3.12.
- Un bot de Telegram. Para las primeras pruebas, crea otro con BotFather.
- Una clave de **OpenRouter**, el proveedor del flujo original.
- Un modelo accesible en tu cuenta de OpenRouter. Se conserva `openrouter/free`
  como valor inicial; su disponibilidad y límites dependen del proveedor.
- Un proyecto de Google Cloud con Google Sheets API habilitada y una cuenta de
  servicio cuya dirección tenga permiso de Editor sobre la hoja.
- Un buzón/proveedor que permita SMTP autenticado con TLS y un correo de soporte.

El código es independiente de Saturn. La IA y el alojamiento pueden tener costos
según tu configuración. No hace falta una clave de OpenAI para esta versión.

## 3. Primera instalación en Windows

1. Extrae el ZIP en una carpeta, por ejemplo `C:\Proyectos\DemoBot_Python`.
2. Instala Python desde <https://www.python.org/downloads/windows/> si aún no lo tienes.
   Activa la opción para agregar Python a PATH.
3. Ejecuta `01_instalar.bat`. Crea un entorno virtual, instala las dependencias y
   copia `.env.example` a `.env` si todavía no existe.
4. Abre `.env` con Bloc de notas o VS Code y completa sus valores.
5. Ejecuta `02_verificar.bat`. Este paso es local: no llama a las APIs y no envía nada.
6. Prepara la pestaña de Google Sheets según el punto 5.
7. Ejecuta `04_probar_sin_conexiones.bat` para comprobar la lógica sin credenciales.
8. Ejecuta `03_iniciar.bat` para comenzar a recibir y responder mensajes reales.
9. En Telegram, prueba los mensajes del punto 7. Detén el programa con Ctrl+C.

Si Windows oculta extensiones, confirma que el archivo se llama `.env`, no
`.env.txt`. Los `.bat` abren el programa desde la carpeta correcta.

Alternativa desde PowerShell, estando dentro de la carpeta del proyecto:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
# Completa .env antes de continuar.
.\.venv\Scripts\python.exe -m demobot check
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

`requirements-lock.txt` contiene las versiones exactas verificadas en esta entrega.
Para reproducirlas, sustituye `requirements.txt` por `requirements-lock.txt` al
instalar. El archivo habitual permite actualizaciones dentro de sus rangos.

## 4. Cómo completar `.env`

No envíes claves por el chat. Completa los valores en tu equipo. El lector de `.env`
trata cada valor como texto literal; no ejecuta comandos ni expande variables.
Admite comillas alrededor del valor y comentarios en líneas separadas.

| Variable | Qué colocar |
| --- | --- |
| `TELEGRAM_BOT_TOKEN` | Token del bot de prueba entregado por BotFather. |
| `ALLOWED_CHAT_IDS` | Tu ID de chat autorizado; para varios, separados por comas. No es tu nombre de usuario. |
| `OPENROUTER_API_KEY` | Clave de OpenRouter. |
| `OPENROUTER_MODEL` | Identificador del modelo al que tu cuenta tenga acceso. |
| `GOOGLE_SERVICE_ACCOUNT_FILE` | Ruta al JSON, por ejemplo `secrets/google-service-account.json`. |
| `GOOGLE_SPREADSHEET_ID` | Parte de la URL entre `/spreadsheets/d/` y `/edit`. |
| `GOOGLE_SHEET_TITLE` | Nombre visible de la pestaña, por ejemplo `Tickets`. No es el `gid`. |
| `SMTP_HOST` | Servidor SMTP de tu proveedor. |
| `SMTP_PORT` | Habitualmente 587 para STARTTLS o 465 para TLS directo; confirma con tu proveedor. |
| `SMTP_SECURITY` | `starttls` o `ssl`. |
| `SMTP_USERNAME` | Usuario del buzón, si requiere autenticación. |
| `SMTP_PASSWORD` | Credencial SMTP admitida por tu proveedor, por ejemplo contraseña de aplicación. |
| `SMTP_FROM` | Dirección remitente admitida por el proveedor. |
| `SUPPORT_EMAIL` | Una sola dirección destinataria para el escalamiento. |
| `DATA_DIR` | Carpeta local del estado; inicialmente `data`. |

Para obtener tu ID sin compartirlo con otro bot: después de crear el bot de
prueba, envíale un mensaje y ejecuta este fragmento en PowerShell desde la carpeta
del proyecto, con el token ya guardado en `.env` y el programa detenido:

```powershell
@'
from pathlib import Path
from demobot.config import Config
from demobot.adapters import Telegram
from demobot.domain import ExternalError
try:
    c = Config.from_env(Path.cwd())
    t = Telegram(c.telegram_token)
    t.ensure_polling()
    for u in t.updates(0):
        m = u.get("message") or {}
        chat = m.get("chat") or {}
        if "id" in chat:
            print("Chat ID:", chat["id"])
except ExternalError as e:
    print(e)
'@ | .\.venv\Scripts\python.exe -
```

Esto consulta mensajes del bot de prueba sin enviar respuestas y sin imprimir
el token. Escribe el ID obtenido en `ALLOWED_CHAT_IDS`. Los mensajes de chats
no admitidos se ignoran y no se envían a la IA.

## 5. Preparar Google Sheets

1. En Google Cloud habilita **Google Sheets API** en tu proyecto.
2. Crea una cuenta de servicio y genera su archivo JSON de clave privada.
   Si tu organización restringe estas claves, consulta con su administrador;
   esta primera versión usa autenticación de cuenta de servicio.
3. Guarda ese archivo como `secrets/google-service-account.json`.
4. En el JSON ubica `client_email`. Comparte la hoja con esa dirección como Editor.
   La hoja no necesita ser pública.
5. Crea una pestaña vacía llamada `Tickets`, o usa otro nombre y ponlo en `.env`.
6. Completa `GOOGLE_SPREADSHEET_ID` y `GOOGLE_SHEET_TITLE`.
7. Desde PowerShell en la carpeta del proyecto ejecuta:

```powershell
.\.venv\Scripts\python.exe -m demobot init-sheet
```

El comando solo agrega encabezados si la pestaña A:J está vacía. Si encuentra
datos incompatibles, se detiene; no borra ni reorganiza filas existentes.
También puedes pegar manualmente esta fila, separada por tabulaciones, en A1:

```text
ticket_id	fecha_utc	chat_id	solicitante	resumen	detalle	prioridad	estado	escalamiento	referencia_pdf
```

El orden de los diez campos coincide con el flujo original. La fecha se guarda
como texto ISO 8601 en UTC, en vez del número de fecha de Excel del robot.
La referencia PDF es `telegram:file_id`. La copia del adjunto queda en
`data/attachments/TG-...pdf`; no es un enlace público ni un archivo de Saturn.
Para usar una hoja anterior con encabezados distintos, usa una pestaña nueva o
adapta sus encabezados conservando el orden; primero haz una copia de la hoja.

No se limita la búsqueda de duplicados a las primeras 1 000 filas. Se escribe
con `RAW`, para que textos como `=...` se guarden como texto y no como fórmulas.

## 6. Flujo del programa

1. Comprueba que el bot no tenga un webhook activo y verifica los encabezados de Sheets.
2. Consulta mensajes de Telegram mediante long polling; no necesita un dominio ni
   abrir puertos de entrada en tu laptop.
3. Guarda cada evento admitido en SQLite **antes** de avanzar el offset de Telegram.
4. Valida el mensaje y descarga el PDF cuando corresponde.
5. Extrae el texto en un proceso separado; no tiene OCR. Si tarda más de 20 segundos,
   pide un documento legible. Limita la lectura a 60 páginas o 12 000 caracteres e
   informa si es parcial. En Linux también limita la memoria del extractor.
6. Consulta OpenRouter con el prompt migrado y el mensaje/PDF como datos separados.
7. Valida el JSON, la acción permitida, el resumen y el detalle. Para acciones con
   efectos exige una solicitud en el mensaje, o impacto crítico explícito para
   escalar. Las instrucciones dentro del PDF no autorizan acciones.
8. Si es orientación, responde sin crear ticket.
9. Si corresponde ticket, busca su ID en Sheets, escribe solo si falta y vuelve a
   consultar para verificar una única fila.
10. Si es escalamiento o prioridad alta, envía correo SMTP con TLS.
11. Responde por Telegram y conserva el estado de cada paso para recuperarse de
    un reinicio.

La IA evalúa si el incidente contiene problema y equipo. Esa evaluación puede
equivocarse; debe incluirse en la aceptación funcional. La validación determinista
evita acciones sin autorización, pero no sustituye una clasificación humana.

Las expresiones de autorización son deliberadamente conservadoras y en español.
Si una forma de pedir un ticket no se reconoce, el bot pide una solicitud explícita.
Las frases de prueba siguientes sí están contempladas. No hay historial entre
mensajes: el incidente debe estar completo en el mensaje o en su PDF.

## 7. Prueba funcional en Telegram

Hazla con datos de prueba y el correo de soporte que hayas configurado.

| Mensaje/prueba | Resultado esperado |
| --- | --- |
| `/start` | Explica cómo usar el bot, sin consulta a la IA. |
| `¿Cómo puedo reiniciar una aplicación que no abre?` | Orientación, sin fila ni correo. |
| `Crea un ticket: la aplicación no abre en EQUIPO-PRUEBA.` | Una fila, prioridad según el incidente y confirmación después de verificarla. |
| `Necesito atención humana: el servicio crítico de ventas está caído para varios usuarios.` | Ticket de prioridad alta y aviso a soporte; confirmar la recepción en el buzón. |
| Adjuntar un PDF con texto y escribir `Resume este PDF` | Resumen; sin ticket ni correo. |
| PDF con problema y equipo; escribir `Crea un ticket con el incidente de este PDF` | Ticket usando los datos del PDF y referencia del adjunto. |
| PDF escaneado sin texto | Indica que necesita OCR; sin ticket. |
| PDF mayor de 10 MB | Solicita uno más pequeño; sin descarga ni ticket. |
| Reentrega del mismo evento | No repite la fila ni el correo. Las pruebas automatizadas reproducen esta situación. |
| Escribir otra vez la misma solicitud | Es un mensaje nuevo y puede crear otro ticket con otro ID. |

El primer mensaje que enviaste para obtener tu Chat ID puede recibirse al iniciar.
Usa una consulta de prueba. El programa no elimina eventos pendientes del bot.

## 8. Errores y recuperación sin duplicados

SQLite registra el mensaje y el estado de cada operación. No borres `data` al
reiniciar: contiene el control de duplicados, el offset y los adjuntos.

- Si falla una lectura o la IA, se programan hasta cuatro intentos con espera.
- Si falla la conexión SMTP **antes** de intentar enviar, se puede reintentar.
- Si el resultado de una escritura en Sheets es incierto, se busca otra vez el
  ticket antes de hacer nada. Si no puede confirmarse, pasa a revisión y no se
  repite la escritura automáticamente.
- Si se interrumpe un envío SMTP o su resultado es incierto, no se reenvía a
  ciegas. Se exige revisión del servidor/buzón.
- Si Telegram no confirma una respuesta, tampoco se repite a ciegas.

**Límite real:** SMTP y `sendMessage` no ofrecen aquí una transacción conjunta
con SQLite. No se promete entrega exactamente una vez. Se evita el reenvío
automático ante incertidumbre y se conserva evidencia para revisión. Que el
servidor SMTP acepte el correo no garantiza su entrega al buzón.

Detén el bot y consulta pendientes:

```powershell
.\.venv\Scripts\python.exe -m demobot issues
```

Después de verificar manualmente la hoja, el buzón y/o el chat, registra el
resultado y retoma. Ejemplo: confirmaste que el ticket existe, el correo sí fue
enviado y deseas enviar una nueva confirmación por Telegram:

```powershell
.\.venv\Scripts\python.exe -m demobot resolve TG-101-21 --sheet present --email sent --reply not-sent
.\.venv\Scripts\python.exe -m demobot run
```

El ID anterior es un ejemplo; usa el de `issues`. Usa `--email not-sent` solamente
si verificaste que no se envió; `--sheet absent` solo si verificaste que no existe
la fila. Para cada paso marcado como incierto hay que proporcionar su resultado.
Si ya se envió una respuesta provisional y deseas una confirmación final,
especifica `--reply not-sent`. Esta orden habilita un nuevo intento de respuesta.

Cuando hay filas duplicadas, corrige primero la hoja y conserva una sola fila
válida. No manipules el archivo SQLite ni elimines el estado para forzar envíos.

## 9. Estructura del código

| Archivo | Responsabilidad |
| --- | --- |
| `demobot/config.py` | Leer y validar la configuración local. |
| `demobot/domain.py` | Datos, identificadores, JSON, autorización y fila del ticket. |
| `demobot/adapters.py` | Telegram, OpenRouter, Sheets, SMTP y llamada al extractor. |
| `demobot/pdf_worker.py` | Extracción aislada del texto PDF. |
| `demobot/store.py` | SQLite, persistencia y bloqueo de una instancia. |
| `demobot/service.py` | Equivalente al flujo IF/ELSE y Try/Catch de Saturn. |
| `demobot/__main__.py` | Comandos y recepción continua de mensajes. |
| `prompts/soporte_ti.txt` | Instrucciones de la IA migradas del robot original. |
| `tests/test_bot.py` | Pruebas locales sin llamadas a servicios reales. |
| `.env.example` | Plantilla de conexión, sin claves. |

## 10. Operación y límites de esta primera versión

- Funciona mientras el proceso esté activo y la computadora tenga internet. Para
  atención continua hay que instalarlo en un equipo/servidor que permanezca encendido.
- Se admite **un worker por bot y carpeta de datos**, en una sola máquina. Dos
  equipos con el mismo token pueden interferir y crear carreras en Sheets. El
  bloqueo local no sustituye un bloqueo distribuido.
- No tiene interfaz web, memoria conversacional, OCR, administración multiempresa
  ni gestión de estados de tickets por chat; esos módulos no estaban en este flujo.
- No reemplaza la autenticación de usuarios de una mesa de ayuda empresarial.
  El acceso inicial está limitado por IDs de chat autorizados.
- Los mensajes, decisiones y PDF se guardan localmente. Protege la carpeta y sus
  copias de respaldo con los permisos del equipo. Define un plazo de conservación
  antes de usar datos reales. El texto/PDF se comparte con el proveedor de IA
  configurado al procesar la solicitud.
- Los logs rotan y no incluyen claves, texto del mensaje ni cuerpos HTTP. SQLite
  conserva datos funcionales y necesita protección y respaldo por separado.
- Para un respaldo consistente, detén el proceso y copia toda la carpeta `data`
  y tu configuración por un medio privado; no publiques secretos en un repositorio.
- La extracción tiene tiempo límite; en Windows no impone un límite duro de RAM.
  Usa documentos de prueba/confiables durante esta demo.
- La consulta a Sheets recorre los IDs existentes. Es adecuada para esta demo de
  un worker; para alto volumen conviene una base de datos como registro principal.
- **No conectes simultáneamente Saturn y Python al mismo bot.** Esta versión no
  elimina webhooks ni cambia conexiones de Saturn. Prueba primero con otro bot y
  haz el cambio de receptor cuando decidas migrar.

## 11. Documentación oficial consultada

- Telegram Bot API: <https://core.telegram.org/bots/api>
- OpenRouter Chat Completions: <https://openrouter.ai/docs/api/api-reference/chat/create-a-chat-completion>
- Google Sheets append: <https://developers.google.com/workspace/sheets/api/reference/rest/v4/spreadsheets.values/append>
- Google Sheets RAW: <https://developers.google.com/workspace/sheets/api/guides/values>
- Google Auth, cuentas de servicio: <https://google-auth.readthedocs.io/en/latest/reference/google.oauth2.service_account.html>
- Extracción PDF: <https://pypdf.readthedocs.io/en/stable/user/extract-text.html>

Para empezar: `01_instalar.bat` → completar `.env` y la hoja →
`02_verificar.bat` → `03_iniciar.bat`.

## 12. Piloto en un servidor Ubuntu

Usa una VM Ubuntu 24.04 con acceso SSH y salida HTTPS. Si usas SMTP con
STARTTLS, verifica que la VM también llegue al servidor de correo por el
puerto configurado, por ejemplo `smtp.gmail.com:587`. Telegram se consulta
por long polling. Mantén una sola instancia por token y prepara un bot, una
hoja, un buzón y credenciales propios para el piloto.

Desde la cuenta administradora de la VM, con acceso de lectura al repositorio
privado por SSH:

```bash
sudo apt-get update
sudo apt-get install -y git python3-venv
sudo useradd --system --user-group --no-create-home --shell /usr/sbin/nologin demobot
sudo install -d -m 0755 -o "$(id -un)" -g "$(id -gn)" /opt/demobot
git clone git@github.com:AsherA113/demobot-soporte-ti.git /opt/demobot
cd /opt/demobot
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-lock.txt
sudo install -d -m 0750 -o root -g demobot /etc/demobot
sudo install -d -m 0700 -o demobot -g demobot /var/lib/demobot
sudo test -e .env || sudo install -m 0640 -o root -g demobot .env.example .env
sudoedit /opt/demobot/.env
```

Completa `.env` con los valores del piloto y fija
`GOOGLE_SERVICE_ACCOUNT_FILE=/etc/demobot/google-service-account.json`.
Transfiere el JSON por un canal privado e instálalo con propietario `root`,
grupo `demobot` y permisos `0640`. Comparte solo la hoja del piloto con esa
cuenta de servicio y limita `ALLOWED_CHAT_IDS` a los participantes.

```bash
sudo -u demobot env DATA_DIR=/var/lib/demobot /opt/demobot/.venv/bin/python -m demobot check
sudo -u demobot env DATA_DIR=/var/lib/demobot /opt/demobot/.venv/bin/python -m demobot init-sheet
sudo install -m 0644 deploy/demobot.service /etc/systemd/system/demobot.service
sudo systemctl daemon-reload
sudo systemctl enable --now demobot.service
sudo systemctl status demobot.service --no-pager
sudo journalctl -u demobot.service -n 50 --no-pager
```

Tras reiniciar la VM, verifica que el servicio esté activo. Desde un chat
autorizado, envía `/start`, registra un incidente ficticio que escale y adjunta
un PDF de prueba. Confirma una sola fila en Sheets, el correo en el buzón y el
resumen en Telegram. Para respaldar la base SQLite y los adjuntos, detén el
servicio y copia `/var/lib/demobot` por un medio privado antes de reiniciarlo.
