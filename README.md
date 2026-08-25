# Alerta diaria BOE + BOIB — espacios naturales protegidos

Revisa cada día los sumarios del **BOE** y del **BOIB** (Illes Balears), busca las
disposiciones relacionadas con espacios naturales protegidos y planes de gestión, y
envía un correo con lo que encuentra. Si no hay nada, no envía nada.

```
09:00  →  sumario del BOE (todos los días)
       →  sumario del BOIB (solo martes, jueves y sábado)
       →  filtro por palabras clave (castellano y catalán)
       →  email vía Resend  ·  registro en alertas.log
```

---

## 1. Instalación

Requiere Python 3.10 o superior.

```bash
git clone <url-del-repo> alertas-boe-boib
cd alertas-boe-boib

python3 -m venv .venv
source .venv/bin/activate          # en Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Solo hay dos dependencias: `requests` y `python-dotenv`.

## 2. Configurar el `.env`

El `.env` está en `.gitignore` y **nunca se sube al repositorio**, así que en un clon
recién hecho hay que crearlo a partir de la plantilla:

```bash
cp .env.example .env
nano .env        # o el editor que prefieras
```

Ábrelo y pega tu API key de [Resend](https://resend.com/api-keys):

```ini
RESEND_API_KEY=re_tu_clave_aqui
RESEND_FROM=Alertas BOE/BOIB <onboarding@resend.dev>
ALERT_TO=nusaque@gmail.com
```

| Variable | Para qué sirve |
|---|---|
| `RESEND_API_KEY` | **Obligatoria.** Tu clave de Resend. Empieza por `re_`. |
| `RESEND_FROM` | Remitente. Ver el aviso de abajo. |
| `ALERT_TO` | Destinatario(s), separados por comas. |
| `ALERT_REPLY_TO` | Opcional, dirección de respuesta. |
| `BOE_FULL_TEXT` | `1` para buscar también en el cuerpo de las disposiciones del BOE. |
| `BOIB_LANGS` | Idiomas del BOIB a consultar (por defecto `es,ca`). |
| `ALERTAS_LOG` | Ruta alternativa del fichero de log. |

> **Sobre el remitente:** con `onboarding@resend.dev` Resend solo te deja enviar
> correo **a la dirección con la que te registraste**. Si `nusaque@gmail.com` no es
> esa dirección, verifica un dominio propio en Resend → *Domains* y pon ese dominio
> en `RESEND_FROM`. Si no, la API responderá un error 403 que verás en `alertas.log`.

## 3. Probar antes de automatizar

```bash
python -m alertas --test                       # revisa el día de hoy
python -m alertas --test --date 2026-08-11     # revisa un día concreto
```

`--test` imprime los resultados por consola y **no envía ningún correo**.

Para lanzar un envío real de prueba, quita `--test`:

```bash
python -m alertas --date 2026-08-11
```

## 4. Dejarlo en cron

```bash
scripts/install_cron.sh              # instala la tarea diaria a las 09:00
scripts/install_cron.sh --status     # comprobar que está activa
scripts/install_cron.sh --hora 7     # cambiar la hora (reinstala, no duplica)
scripts/install_cron.sh --uninstall  # quitarla
```

La línea que se instala es:

```cron
0 9 * * * /ruta/al/proyecto/scripts/run_alertas.sh >> /ruta/al/proyecto/cron.out 2>&1 # alertas-boe-boib
```

**Verificar que el cron está funcionando:**

```bash
crontab -l                       # la línea debe aparecer aquí
tail -f alertas.log              # el registro del script, una entrada por ejecución
cat cron.out                     # lo que cron capture de la salida estándar
scripts/run_alertas.sh --test    # ejecutar el envoltorio a mano, como hace cron
```

Si la línea está en el `crontab` pero `alertas.log` no crece a las 9:00, casi siempre
es que el demonio de cron no está activo (`systemctl status cron` en Linux) o que el
ordenador estaba apagado a esa hora — cron no recupera las ejecuciones perdidas.

<details>
<summary>macOS y Windows</summary>

En **macOS** cron funciona, pero el sistema puede pedir permiso de "Acceso total al
disco" para `/usr/sbin/cron` en *Ajustes → Privacidad y seguridad*. La alternativa
nativa es un agente `launchd` con `StartCalendarInterval`.

En **Windows**, usa el Programador de tareas y apunta la acción a
`ruta\.venv\Scripts\python.exe` con el argumento `-m alertas`, con el directorio de
inicio en la carpeta del proyecto.
</details>

---

## Cómo filtra (importante)

Las palabras clave están en [`keywords.txt`](keywords.txt), repartidas en tres bloques
porque no todas tienen el mismo valor:

| Bloque | Qué contiene | Dónde se busca |
|---|---|---|
| `[tema]` | Natura 2000, ZEC, ZEPA, reserva marina, Posidonia, Serra de Tramuntana… | título **y** texto |
| `[tema-titulo]` | Nombres cortos o ambiguos: Cabrera, Tagomago, Costa Sud, Cap Vermell… | solo título |
| `[tramite]` | información pública, alegaciones, exposición pública… | título y texto |

**Por defecto una disposición solo salta si coincide con algo de `[tema]` o
`[tema-titulo]`.** Los términos de `[tramite]` no disparan la alerta por sí solos:
sirven para marcar la entrada como **PLAZO ABIERTO** y ponerla la primera del correo,
porque indican que se puede presentar alegaciones.

Esto no es un capricho: sobre tres días reales de BOIB, el filtro literal (cualquier
palabra, título o texto) devolvió 68 coincidencias, y 64 venían de "alegaciones" o
"información pública" en el pie de bolsas de trabajo, cuentas municipales y ayudas
fotovoltaicas. El bloque `[tema-titulo]` existe por lo mismo: "Cabrera" es un apellido
muy común y "Migjorn de Mallorca" es también una mancomunidad, así que buscarlos en el
cuerpo del texto llenaba el correo de falsos positivos.

Si prefieres el comportamiento literal, tienes los tres modos:

```bash
python -m alertas --test --modo tema     # por defecto: exige un tema
python -m alertas --test --modo todo     # literal: cualquier palabra, título o texto
python -m alertas --test --modo titulo   # cualquier palabra, pero solo en el título
```

Para ajustar el filtro, edita `keywords.txt` (una palabra por línea, `#` para
comentar) y mueve los términos entre bloques. La búsqueda ignora mayúsculas, tildes,
guiones, apóstrofes y el punt volat: `informacion publica` encuentra "Informació
Pública", y `al·legacions` encuentra también "al.legacions". Los acrónimos en
mayúsculas (`ZEC`, `ZEPA`, `AMP`, `PRUG`) se buscan respetando mayúsculas y como
palabra completa, para que "AMP" no marque "AMPA" ni "ampliación".

## Opciones de la línea de comandos

```
--test                 Filtra y muestra por consola, sin enviar correo.
--date AAAA-MM-DD      Día a revisar (por defecto, hoy).
--modo tema|todo|titulo Política de filtrado (ver arriba).
--source all|boe|boib  Consultar una sola fuente.
--force-boib           Consultar el BOIB aunque no sea martes, jueves o sábado.
--boe-full-text        Descargar también el texto completo de cada disposición del BOE.
--no-boe-full-text     Buscar solo en los títulos del BOE (por defecto).
--boib-langs es,ca     Idiomas del BOIB en los que buscar.
--keywords FICHERO     Usar otra lista de palabras clave.
--log-file FICHERO     Usar otro fichero de log.
-v, --verbose          Log detallado.
```

Sobre `--boe-full-text`: el BOE publica del orden de 300 disposiciones al día, así que
esta opción dispara unas 300 peticiones extra (tarda ~10 s con descargas en paralelo).
Viene desactivada porque el texto íntegro de un anuncio estatal casi nunca menciona un
espacio balear sin decirlo también en el título. El BOIB sí se busca siempre a texto
completo, porque su XML ya trae el cuerpo junto con el título, sin peticiones extra.

## De dónde salen los datos

**BOE** — API de datos abiertos, JSON:

```
https://www.boe.es/datosabiertos/api/boe/sumario/AAAAMMDD
```

Devuelve `404` los días sin boletín (domingos y algunos festivos), que el script trata
como "hoy no hay nada", no como error. El texto íntegro de cada disposición está en el
`url_xml` que da el propio sumario.

**BOIB** — RDF/XML de `caib.es/eboibfront`. No hay un endpoint por fecha, así que el
script encadena tres llamadas:

```
1. canal RSS con los últimos boletines, para traducir fecha → idBoib
   https://www.caib.es/eboibfront/indexrss.do?lang=ca

2. RDF del sumario del boletín, con la lista de disposiciones del día
   https://www.caib.es/eboibfront/{es|ca}/{año}/{idBoib}/rdf

3. XML de cada disposición: título (env:sumariEnviament) y texto (env:contingut)
   https://www.caib.es/eboibfront/{es|ca}/{año}/{idBoib}/{idEnviament}/{slug}/xml
```

Detalles que el script tiene en cuenta:

- El RSS solo cubre el último mes. Para fechas anteriores (`--date` antiguo), estima
  el `idBoib` a partir de una fecha ancla y la cadencia de tres boletines por semana,
  y va corrigiendo con la `but:dataPublicacio` de cada intento hasta acertar.
- Las **disposiciones generales** (Sección I) usan URLs de tipo ELI
  (`/eboibfront/eli/es-ib-…/dof/spa/xml`) con otra raíz XML. Los metadatos se leen
  siempre del contenido del XML, nunca de la forma de la URL, para no perderlas.
- El BOIB es bilingüe y una misma disposición tiene el mismo `idEnviament` en catalán
  y en castellano. Se consultan ambos idiomas y basta con que coincida en uno.
- También recoge las ediciones extraordinarias contiguas de la misma fecha.

## Errores y registro

Nada de lo que pase en la red tumba el script: cada fuente va en su propio `try`, los
fallos de red se reintentan (3 intentos con espera creciente) y todo queda en
`alertas.log`, que rota al llegar a 2 MB.

```bash
tail -f alertas.log
```

El script termina con código `1` si hubo alguna incidencia (una fuente caída, un envío
fallido) y `0` si todo fue bien, para que se pueda vigilar desde cron.

## Pruebas

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

47 pruebas que cubren la normalización de texto, los tres modos de filtrado, el parseo
del sumario del BOE (incluidos los casos en que la API devuelve un objeto en vez de una
lista), el parseo del RDF del BOIB y de las URLs ELI, el maquetado del correo y el
comportamiento ante fallos de red. No hacen ninguna petición real.

## Estructura

```
alertas/
  cli.py            argumentos, orquestación y control de errores
  config.py         carga del .env
  matching.py       normalización de texto y filtrado por palabras clave
  models.py         la clase Entry
  http_client.py    sesión HTTP con reintentos y timeouts
  report.py         asunto, cuerpo HTML y cuerpo en texto plano
  notifier.py       envío con la API de Resend
  sources/boe.py    sumario del BOE
  sources/boib.py   RSS + RDF del BOIB
scripts/
  run_alertas.sh    envoltorio que usa cron
  install_cron.sh   instalar / comprobar / quitar la tarea
keywords.txt        las palabras clave, en tres bloques
tests/              47 pruebas, sin red
```

## Decisiones que puede que quieras revisar

- **Si un día no hay coincidencias, no se envía nada.** Era una de las dos opciones
  planteadas; se eligió esta por ser la que menos ruido genera. Un resumen semanal
  requeriría guardar estado entre ejecuciones.
- **El filtrado por defecto exige una palabra de tema**, en vez del OR literal sobre
  toda la lista. El motivo, con números, está en la sección "Cómo filtra".
- **El BOIB solo se consulta martes, jueves y sábado**, como se pidió. Las ediciones
  extraordinarias de otros días se pueden revisar a mano con `--force-boib`.
