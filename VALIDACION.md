# Verificación de la entrega

Fecha: 6 de noviembre de 2026. Versión: 1.0.0.

- 48 pruebas locales aprobadas con Python 3.12 y las dependencias del archivo requirements-lock.txt.
- Sintaxis de todos los módulos verificada.
- Extracción real de texto de un PDF mínimo y rechazo de un PDF corrupto.
- Integraciones Telegram/OpenRouter/Sheets/SMTP simuladas: no se consumieron claves ni se hicieron envíos reales.
- Se comprobaron orientación, tickets, escalamiento, PDFs, idempotencia, reintentos, reinicios y resultados externos inciertos.
- Cliente Google Auth y dependencias instalados correctamente en un entorno virtual limpio.
- El comando check detecta la configuración pendiente sin exponer claves ni llamar a APIs.

Pendiente de aceptación en el equipo del usuario:

1. Instalación mediante los archivos BAT en Windows (las pruebas se ejecutaron en Linux).
2. Autenticación de Telegram, OpenRouter, Google y SMTP con las credenciales del usuario.
3. Recepción de consultas y registro/verificación en la hoja real.
4. Comprobación del correo en el buzón de soporte.
5. Evaluación de la clasificación de IA con los casos reales del usuario.

No se afirma que el bot esté activo ni que las conexiones reales hayan sido probadas.
