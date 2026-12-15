#!/usr/bin/env python3
# ════════════════════════════════════════════════════════════════════════════
#  ACTUALIZADOR DEL TABLERO "INDICADORES INDEC"
# ════════════════════════════════════════════════════════════════════════════
#
#  QUÉ HACE, EN UNA FRASE
#  Va a la API del INDEC, baja los datos de EMAE, EMAE Construcción, IPC e ICC,
#  y los guarda en el archivo indec_datos.js, que es el que lee la página
#  (index.html). También pasa la planilla del Índice Construya (construya.csv)
#  a construya_datos.js.
#
#  QUIÉN LO CORRE
#  En GitHub lo corre solo el "despertador" (.github/workflows/actualizar.yml)
#  tres veces por día. También se puede correr a mano en una compu con Python:
#      python actualizar_indec.py
#
#  CÓMO LEER ESTE ARCHIVO
#  - Todo lo que empieza con # (numeral) es un comentario: una nota para
#    personas. La computadora lo ignora.
#  - El texto entre tres comillas (""" ... """) también es una nota: Python lo
#    guarda como descripción, pero no lo ejecuta.
#  - El programa está dividido en "funciones" (bloques que empiezan con def).
#    Cada función es una tarea con nombre, como una receta: se escribe una vez y
#    se usa cuando hace falta. El orden en que se ejecutan está al final, en
#    la función main() ("principal").
#  - La sangría (los espacios al principio de cada línea) NO es decorativa:
#    en Python indica qué líneas van adentro de qué bloque. No hay que tocarla.
#
#  EL RECORRIDO COMPLETO (lo que hace main(), al final del archivo)
#    1. construya()       → lee construya.csv y escribe construya_datos.js
#    2. leer_consultas()  → busca en index.html la lista de qué pedirle al INDEC
#    3. leer_token()      → consigue el token (la "llave" de la API)
#    4. leer_previo()     → abre los datos de la vez anterior, por si algo falla
#    5. bajar()           → para cada serie, pide los datos a la API (usa pedir()
#                           y url_de()). Las que fallan se reintentan al final,
#                           después de esperar 1 y 2 minutos ("segunda vuelta").
#                           Si una serie llega más vieja que la que ya había, se
#                           conserva la anterior (protección, ver es_mas_vieja()).
#    6. escribe indec_datos.js con todo lo bajado
# ════════════════════════════════════════════════════════════════════════════
"""
Plan B del tablero "Indicadores INDEC".

Baja de la API del INDEC los mismos datos que consulta el HTML y los guarda en
indec_datos.js, en esta misma carpeta. Al abrirse, el HTML levanta ese archivo
solo. Sirve si el navegador no puede consultar la API directo (por ejemplo, por
el proxy de la empresa).

Uso:
    python actualizar_indec.py

El token se toma de indec_config.js (en esta carpeta) o de la variable de
entorno INDEC_API_TOKEN. Solo usa la biblioteca estándar de Python 3.

También pasa construya.csv (el Índice Construya, que se carga a mano una vez
por mes) a construya_datos.js, que es el formato que lee el tablero.

Para que se actualice solo, programalo una vez por día después de las 16 h
(Programador de tareas en Windows, cron en Mac o Linux).
"""

# ─── HERRAMIENTAS ────────────────────────────────────────────────────────────
# "import" trae herramientas que ya vienen con Python (no hay que instalar
# nada). Es como sacar utensilios del cajón antes de cocinar:
import json            # leer y escribir datos en formato JSON (el que usa la API)
import os              # leer configuraciones del sistema (ej.: el token en GitHub)
import pathlib         # manejar carpetas y nombres de archivos
import re              # buscar patrones de texto (ej.: "una fecha tipo 2026-10")
import sys             # mostrar mensajes de error y terminar el programa
import time            # saber la hora actual y hacer pausas
import urllib.error    # reconocer los errores de conexión a internet
import urllib.parse    # armar direcciones web con caracteres especiales
import urllib.request  # conectarse a internet y pedir una página o dato

# ─── DATOS FIJOS ─────────────────────────────────────────────────────────────
# Dirección base de la API del INDEC. Todas las consultas empiezan así.
# (Si existiera una configuración llamada INDEC_API_BASE, usaría esa; si no,
# usa la dirección oficial.)
BASE = os.environ.get("INDEC_API_BASE", "https://api.indec.gob.ar/v1/")

# AQUI = la carpeta donde está guardado este programa. Todos los archivos que
# lee y escribe (index.html, construya.csv, los .js) están en esa misma carpeta.
AQUI = pathlib.Path(__file__).resolve().parent

# DESTINO = el archivo donde se guardan los datos del INDEC para la página.
DESTINO = AQUI / "indec_datos.js"


# ════════════════════════════════════════════════════════════════════════════
#  1) QUÉ HAY QUE PEDIRLE AL INDEC
# ════════════════════════════════════════════════════════════════════════════
def leer_consultas():
    """Las consultas viven en el HTML, así el script y la página piden lo mismo."""
    # La lista de series a bajar (EMAE, IPC, ICC, etc.) no está escrita acá,
    # sino adentro de index.html, en un bloque marcado con id="consultas".
    # Así, si algún día se cambia qué se consulta, se cambia en un solo lugar.
    #
    # Recorre los archivos .html de la carpeta...
    for html in sorted(AQUI.glob("*.html")):
        texto = html.read_text(encoding="utf-8")
        # ...busca el bloque <script ... id="consultas"> ... </script>...
        m = re.search(r'<script type="application/json" id="consultas">(.*?)</script>', texto, re.S)
        if m:
            # ...y si lo encuentra, lo convierte en una lista que Python entiende.
            return json.loads(m.group(1))
    # Si no encontró ningún HTML con ese bloque, se detiene con este aviso.
    sys.exit("No encontré el HTML del tablero en esta carpeta.")


# ════════════════════════════════════════════════════════════════════════════
#  2) LA LLAVE DE LA API (EL TOKEN)
# ════════════════════════════════════════════════════════════════════════════
def leer_token():
    # Primero mira si el token está guardado como configuración del sistema
    # (variable de entorno INDEC_API_TOKEN). Así lo recibe en GitHub: el
    # despertador se lo pasa desde los "Secrets" del repositorio, sin que el
    # token quede escrito en ningún archivo público.
    t = os.environ.get("INDEC_API_TOKEN", "").strip()
    if t:
        return t
    # Si no lo encontró ahí (por ejemplo, corriéndolo en una compu), lo busca
    # en el archivo indec_config.js de esta carpeta, en la línea
    # INDEC_TOKEN = "....".
    cfg = AQUI / "indec_config.js"
    if cfg.exists():
        m = re.search(r'INDEC_TOKEN\s*=\s*["\']([^"\']+)["\']', cfg.read_text(encoding="utf-8"))
        if m:
            return m.group(1).strip()
    # Sin token no se puede seguir: se detiene y avisa.
    sys.exit("Falta el token: ponelo en indec_config.js o en la variable INDEC_API_TOKEN.")


# Un tipo de error con nombre propio: "el INDEC rechazó el token". Se separa de
# los demás errores porque, si la llave no sirve, no tiene sentido seguir
# intentando con las otras series.
class ErrorToken(RuntimeError):
    pass


# ════════════════════════════════════════════════════════════════════════════
#  3) PEDIRLE UNA PÁGINA DE DATOS A LA API
# ════════════════════════════════════════════════════════════════════════════
def pedir(url, token):
    # Hace hasta 4 intentos (intento = 1, 2, 3, 4), por si la API está lenta
    # o caída un momento.
    for intento in range(1, 5):
        # Arma el pedido: la dirección (url) y unos "encabezados", que son datos
        # que viajan con el pedido. El más importante es Authorization: ahí va
        # el token, que es lo que le demuestra al INDEC que tenemos permiso.
        req = urllib.request.Request(url, headers={
            "Authorization": "Bearer " + token,
            "Accept": "application/json",            # "respondeme en formato JSON"
            "User-Agent": "tablero-indicadores-indec",  # nombre con el que nos presentamos
        })
        try:
            # Envía el pedido (espera hasta 60 segundos la respuesta) y
            # convierte lo que llega en una lista de filas.
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            # La API respondió, pero con un código de error.
            # 429 = "demasiados pedidos, esperá"; 500 o más = falla del servidor
            # del INDEC. En esos casos espera un poco (1,5 s, 3 s, 4,5 s) y
            # vuelve a intentar.
            if (e.code == 429 or e.code >= 500) and intento < 4:
                time.sleep(1.5 * intento)
                continue
            detalle = e.read().decode("utf-8", "replace")[:300]
            # 401 o 403 = el token no sirve (vencido o mal copiado).
            if e.code in (401, 403):
                raise ErrorToken(f"El INDEC rechazó el token (HTTP {e.code})") from None
            # Cualquier otro error: lo informa con el detalle que dio la API.
            raise RuntimeError(f"HTTP {e.code}: {detalle}") from None
        except urllib.error.URLError as e:
            # No hubo respuesta (sin internet, la API no contesta, etc.).
            # Espera y reintenta; si falla las 4 veces, avisa.
            if intento < 4:
                time.sleep(1.5 * intento)
                continue
            raise RuntimeError(f"No se pudo conectar: {e.reason}") from None
    raise RuntimeError("La API no respondió después de varios intentos")


# ════════════════════════════════════════════════════════════════════════════
#  4) ARMAR LA DIRECCIÓN WEB DE CADA CONSULTA
# ════════════════════════════════════════════════════════════════════════════
def url_de(c, variante, offset):
    # Arma una dirección del tipo:
    #   https://api.indec.gob.ar/v1/ipc_nacional?region=eq.Nacional&select=...
    #       &order=...&limit=1000&offset=0
    # - "variante": los filtros (ej.: solo región Nacional, solo nivel general).
    # - select: qué columnas traer.  order: en qué orden.
    # - limit=1000: la API entrega como máximo 1000 filas por vez.
    # - offset: desde qué fila empezar (0, 1000, 2000...), para ir pidiendo
    #   "página por página" cuando hay más de 1000 filas.
    q = dict(variante)
    q.update(select=c["select"], order=c["order"], limit="1000", offset=str(offset))
    # quote() adapta los caracteres especiales (tildes, espacios) para que
    # viajen bien dentro de una dirección web.
    return BASE + c["path"] + "?" + "&".join(
        k + "=" + urllib.parse.quote(str(v), safe="*()") for k, v in q.items())


# ════════════════════════════════════════════════════════════════════════════
#  5) BAJAR UNA SERIE COMPLETA
# ════════════════════════════════════════════════════════════════════════════
def bajar(c, token):
    # Cada serie puede tener varias "variantes" de consulta (plan A, plan B...).
    # Existen porque el INDEC a veces cambia cómo escribe las cosas (ej.:
    # "Nivel general" vs. "NIVEL GENERAL"). Si la primera no trae nada,
    # prueba con la siguiente.
    ultimo = None  # acá guarda el último problema, para informarlo si todo falla
    for i, variante in enumerate(c["variantes"]):
        filas = []
        try:
            # Pide de a 1000 filas (hasta 30 páginas = 30.000 filas como tope).
            for pag in range(30):
                lote = pedir(url_de(c, variante, pag * 1000), token)
                # La respuesta tiene que ser una lista de filas; si no, algo raro pasó.
                if not isinstance(lote, list):
                    raise RuntimeError("respuesta con formato inesperado")
                filas.extend(lote)  # suma este lote a lo que ya tenía
                # Si vinieron menos de 1000, era la última página: corta.
                if len(lote) < 1000:
                    break
            if filas:
                # Consiguió datos: devuelve las filas y qué variante funcionó.
                return filas, i
            ultimo = "la consulta no devolvió filas"
        except ErrorToken:
            # Si el problema es el token, no prueba otras variantes: avisa ya.
            raise
        except RuntimeError as e:
            # Otro problema: lo anota y prueba la siguiente variante.
            ultimo = str(e)
    # Ninguna variante funcionó.
    raise RuntimeError(ultimo or "sin datos")


# ════════════════════════════════════════════════════════════════════════════
#  6) LOS DATOS DE LA VEZ ANTERIOR (RED DE SEGURIDAD)
# ════════════════════════════════════════════════════════════════════════════
def leer_previo():
    # Abre el indec_datos.js que quedó de la corrida anterior. Si hoy falla una
    # serie (por ejemplo, el IPC), se conserva la versión anterior de esa serie
    # en vez de dejar el tablero vacío.
    if not DESTINO.exists():
        return {}  # primera vez: no hay nada previo
    m = re.search(r"window\.INDEC_SNAPSHOT\s*=\s*(\{.*\})\s*;?\s*$", DESTINO.read_text(encoding="utf-8"), re.S)
    if not m:
        return {}
    try:
        return json.loads(m.group(1))
    except ValueError:
        return {}  # si el archivo estaba roto, arranca de cero


# ════════════════════════════════════════════════════════════════════════════
#  7) ÍNDICE CONSTRUYA (PLANILLA CARGADA A MANO)
# ════════════════════════════════════════════════════════════════════════════
# Diccionario para entender meses escritos en castellano ("oct-26" → 10).
MESES_ES = {"ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6, "jul": 7, "ago": 8,
            "sep": 9, "set": 9, "oct": 10, "nov": 11, "dic": 12}


def periodo_de(s):
    """Acepta 2026-10, 2026-10-01, 01/10/2026, oct-26, octubre 2026."""
    # Convierte la fecha de la primera columna del CSV, escrita como sea, al
    # formato único "2026-10". Así no importa cómo la haya tipeado quien cargó.
    s = s.strip().strip('"').lower()  # saca espacios y comillas, pasa a minúsculas
    # ¿Viene como 2026-10 o 2026-10-01?
    m = re.match(r"^(\d{4})[-/](\d{1,2})(?:[-/]\d{1,2})?(?:[ t].*)?$", s)
    if m:
        y, mes = int(m[1]), int(m[2])
    else:
        # ¿Viene como 01/10/2026 (día/mes/año)?
        m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{2,4})$", s)
        if m:
            y, mes = int(m[3]), int(m[2])
        else:
            # ¿Viene como oct-26 u octubre 2026?
            m = re.match(r"^([a-zé]+)[\s\-./]+(\d{2,4})$", s)
            if not m or m[1][:3] not in MESES_ES:
                return None  # no se entiende: la fila se descarta
            y, mes = int(m[2]), MESES_ES[m[1][:3]]
    if y < 100:
        y += 2000  # "26" → 2026
    return f"{y}-{mes:02d}" if 1 <= mes <= 12 else None


def numero(s):
    # Convierte un valor del CSV en número. Acepta "-9,1", "-9.1", "-9,1 %",
    # "+2,3". Si la celda está vacía o dice N/A, devuelve "sin dato" (None).
    s = s.strip().strip('"').replace("%", "").replace("+", "").strip()
    if not s or s.upper() in ("N/A", "NA", "-", "—"):
        return None
    if "," in s:
        # Formato argentino: el punto separa miles y la coma los decimales.
        # "1.234,5" → "1234.5"
        s = s.replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None  # no es un número: queda sin dato


def construya():
    """Pasa construya.csv (cargado a mano) a construya_datos.js para el tablero."""
    src = AQUI / "construya.csv"
    if not src.exists():
        return  # si no hay planilla, no hace nada y sigue con el INDEC
    # Lee el archivo. Prueba primero la codificación moderna (UTF-8) y, si
    # falla, la que usa Excel en Windows (latin-1), para que las tildes salgan bien.
    try:
        texto = src.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        texto = src.read_text(encoding="latin-1")
    lineas = [l for l in texto.splitlines() if l.strip()]  # descarta renglones vacíos
    if len(lineas) < 2:
        print("AVISO construya.csv está vacío", file=sys.stderr)
        return
    # Detecta si las columnas están separadas por ; (Excel en castellano) o por ,
    sep = ";" if lineas[0].count(";") >= lineas[0].count(",") else ","
    filas, malas = {}, 0
    # Recorre cada renglón, salteando el primero (los títulos).
    for l in lineas[1:]:
        c = l.split(sep) + [""] * 6  # separa en columnas (y rellena si faltan)
        p = periodo_de(c[0])
        if not p:
            malas += 1  # fecha ilegible: cuenta la fila como mala y la saltea
            continue
        # Columnas del CSV, en orden: período; índice; var. interanual;
        # var. acumulada; índice desestacionalizado; var. mensual.
        filas[p] = {"p": p, "idx": numero(c[1]), "ly": numero(c[2]), "acum": numero(c[3]),
                    "sa": numero(c[4]), "m": numero(c[5])}
        # (Si un mes aparece dos veces, queda el último renglón.)
    orden = [filas[p] for p in sorted(filas)]  # ordena por fecha
    datos = {"filas": orden, "generado": int(time.time() * 1000)}
    # Escribe construya_datos.js, el formato que lee la página.
    (AQUI / "construya_datos.js").write_text(
        "window.CONSTRUYA = " + json.dumps(datos, separators=(",", ":")) + ";\n", encoding="utf-8")
    # Mensaje para el registro (lo que se ve en GitHub → Actions).
    extra = f", {malas} fila(s) con período ilegible ignoradas" if malas else ""
    ultimo = orden[-1]["p"] if orden else "—"
    print(f"OK    Índice Construya: {len(orden)} meses, último {ultimo}{extra}")


# ════════════════════════════════════════════════════════════════════════════
#  PROGRAMA PRINCIPAL: el orden en que se hace todo
# ════════════════════════════════════════════════════════════════════════════
# ════════════════════════════════════════════════════════════════════════════
#  PROTECCIÓN: NO PUBLICAR UNA SERIE "PARA ATRÁS"
# ════════════════════════════════════════════════════════════════════════════
def ultimo_periodo(filas):
    # Devuelve el mes más reciente de una serie, como número: 202611 = nov-2026.
    # (Si alguna fila no tiene año o mes, la saltea.)
    meses = []
    for f in filas:
        try:
            meses.append(int(f["anio"]) * 100 + int(f["mes"]))
        except (KeyError, TypeError, ValueError):
            pass
    return max(meses) if meses else 0


def es_mas_vieja(nuevas, anteriores):
    # ¿La serie recién bajada termina en un mes ANTERIOR al de la que ya
    # teníamos? Eso no debería pasar nunca (el INDEC no "borra" meses). Si pasa,
    # es casi seguro que agarramos la API a mitad de una recarga, como el
    # 15/12/2026, cuando el IPC llegó cortado en dic-2025. En ese caso conviene
    # quedarse con la versión anterior.
    return ultimo_periodo(nuevas) < ultimo_periodo(anteriores)


# Cuánto esperar antes de cada vuelta extra para las series que fallaron
# (en segundos): 60 = 1 minuto, 120 = 2 minutos. Sirve para cortes cortos de
# conexión, como el "Temporary failure in name resolution" del 15/12/2026.
ESPERAS_REINTENTO = [60, 120]


def main():
    construya()                                          # paso 1: Construya
    consultas, token = leer_consultas(), leer_token()    # pasos 2 y 3: qué pedir y con qué llave
    previo = leer_previo()                               # paso 4: datos anteriores
    datasets = dict(previo.get("datasets", {}))          # arranca con lo anterior...
    ahora = int(time.time() * 1000)                      # hora actual (en milisegundos)
    errores = 0
    pendientes = list(consultas)   # series que todavía hay que bajar
    token_malo = False
    # Paso 5: una primera vuelta por todas las series y, para las que fallaron,
    # hasta dos vueltas más (esperando 1 y 2 minutos antes de cada una).
    for vuelta in range(len(ESPERAS_REINTENTO) + 1):
        if vuelta > 0:
            if not pendientes or token_malo:
                break  # no queda nada pendiente, o el token no sirve: no tiene sentido reintentar
            espera = ESPERAS_REINTENTO[vuelta - 1]
            nombres = ", ".join(c["nombre"] for c in pendientes)
            print(f"...   Reintento {vuelta} en {espera} s para: {nombres}")
            time.sleep(espera)
        fallaron = []
        for c in pendientes:
            try:
                filas, variante = bajar(c, token)
                anteriores = datasets.get(c["id"], {}).get("filas", [])
                if anteriores and es_mas_vieja(filas, anteriores):
                    # Protección: llegó más vieja que la que teníamos → se
                    # descarta la nueva, se conserva la anterior y se avisa.
                    print(f"ERROR {c['nombre']}: la API devolvió datos hasta {ultimo_periodo(filas)}, "
                          f"más viejos que los que ya había (hasta {ultimo_periodo(anteriores)}). "
                          "Se conservan los anteriores.", file=sys.stderr)
                    fallaron.append(c)
                    continue
                # Si la bajó bien, reemplaza la versión anterior por la nueva.
                datasets[c["id"]] = {"filas": filas, "at": ahora}
                extra = f" (consulta alternativa {variante + 1})" if variante else ""
                print(f"OK    {c['nombre']}: {len(filas)} filas{extra}")
            except ErrorToken as e:
                # Token rechazado: avisa y deja de intentar con el resto.
                print(f"ERROR {e}. Generá un token nuevo en api.indec.gob.ar.", file=sys.stderr)
                token_malo = True
                fallaron.append(c)
                break
            except Exception as e:  # noqa: BLE001 - se informa y se sigue con las demás series
                # Otro problema con esta serie: avisa, la deja para la próxima
                # vuelta y sigue con las demás. Mientras tanto se conserva la
                # versión anterior de esta serie.
                print(f"ERROR {c['nombre']}: {e}", file=sys.stderr)
                fallaron.append(c)
        pendientes = fallaron
    # Lo que siguió fallando después de todas las vueltas cuenta como error.
    errores = len(pendientes)
    # Paso 6: arma el paquete final.
    # "ultimaOk" = la última vez que salió todo bien. Si hoy hubo errores,
    # mantiene la fecha anterior (la página lo usa para avisar que hay datos viejos).
    snap = {
        "datasets": datasets,
        "ultimaOk": ahora if errores == 0 else previo.get("ultimaOk", 0),
        "generado": ahora,
    }
    # ...y lo escribe en indec_datos.js.
    DESTINO.write_text("window.INDEC_SNAPSHOT = " + json.dumps(snap, ensure_ascii=False, separators=(",", ":")) + ";\n",
                       encoding="utf-8")
    print(("Listo" if errores == 0 else f"Terminado con {errores} error(es)") + f": {DESTINO}")
    # Termina avisando si salió bien (0) o con errores (1). Con 1, GitHub marca
    # la corrida con una cruz roja, para que se note que algo falló.
    sys.exit(1 if errores else 0)


# Esta línea hace que main() arranque cuando se ejecuta el archivo.
if __name__ == "__main__":
    main()
