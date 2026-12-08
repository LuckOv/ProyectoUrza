"""Subagente de visión por computadora: KARN, el gólem de ojos de plata.

Karn se encarga de:
1. Identificar cartas individuales a partir de una foto o imagen (cámara o archivo),
   traduciendo el nombre al oficial de Scryfall y consultando el stock local y precio en la tienda.
2. Analizar mesas de juego (battlefield) a partir de una foto de la partida,
   extrayendo permanentes, cartas giradas/enderezadas, contadores y recursos,
   y combinándose con Ajani (el juez de reglas) para validar jugadas o sugerir tácticas.
"""

import base64
import json
import os
import re
import time
from io import BytesIO
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

from tienda import cartas, inventario

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

# Google va retirando modelos (el 2.5 Flash ya no se ofrece a cuentas nuevas).
# Si este deja de andar, se cambia en backend/.env con GEMINI_MODELO=... sin tocar el código.
MODELO_VISION = os.getenv("GEMINI_MODELO", "").strip() or "gemini-3.5-flash-lite"
# Si el principal está saturado, sin cupo o retirado, se prueba con estos, en orden.
# Los tres tienen plan gratis y cada uno lleva su propio cupo.
MODELOS = list(dict.fromkeys([MODELO_VISION, "gemini-3.1-flash-lite", "gemini-3.8-flash"]))
SATURADO = (500, 503, 504)
ESPERA_REINTENTO = 2   # segundos
_cliente_gemini = None

NO_ES_CARTA = ("No veo una carta de Magic en esa foto. Probá de nuevo con la carta de frente, "
               "entera y con buena luz.")


def _motivo(e: Exception) -> str:
    """Pasa un error de Gemini a algo que se pueda leer en el chat (el detalle queda en la consola)."""
    print(f"[karn] {type(e).__name__}: {e}")
    codigo = getattr(e, "code", None)
    if codigo == 429:
        return "se terminó el cupo gratis de Gemini por ahora. Esperá un rato y probá de nuevo."
    if codigo == 404:
        return f"el modelo '{MODELO_VISION}' no está disponible. Poné otro en GEMINI_MODELO, en backend/.env."
    if codigo in SATURADO:
        return "Gemini está saturado en este momento. Probá de nuevo en unos segundos."
    if isinstance(e, ValueError):     # no devolvió el JSON que se le pidió
        return "la respuesta llegó incompleta. Probá de nuevo."
    return str(e)[:200]


def _obtener_cliente():
    global _cliente_gemini
    load_dotenv(BASE_DIR / ".env", override=True)
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        return None
    if _cliente_gemini is None:
        try:
            from google import genai
            _cliente_gemini = genai.Client(api_key=api_key)
        except Exception:
            return None
    return _cliente_gemini


def generar(cliente, contenido: list):
    """Le pide una respuesta a Gemini aguantando los problemas pasajeros.

    Saturado: reintenta una vez y pasa al modelo siguiente. Sin cupo o modelo
    retirado: pasa directo al siguiente. Cualquier otro error (ej. clave
    inválida) corta, porque con otro modelo daría lo mismo.
    """
    primer_error = None
    for modelo in MODELOS:
        for intento in (1, 2):
            try:
                return cliente.models.generate_content(model=modelo, contents=contenido)
            except Exception as e:
                codigo = getattr(e, "code", None)
                if codigo not in (*SATURADO, 404, 429):
                    raise
                primer_error = primer_error or e
                print(f"[karn] {modelo} respondió {codigo} (intento {intento})")
                if codigo not in SATURADO:
                    break
                if intento == 1:
                    time.sleep(ESPERA_REINTENTO)
    raise primer_error


def _preparar_imagen_bytes(imagen_bytes: bytes, mime_type: str = "image/jpeg"):
    from google.genai import types
    return types.Part.from_bytes(data=imagen_bytes, mime_type=mime_type)


PALABRAS_TIENDA = (
    "stock", "precio", "sale", "cuesta", "comprar", "reservar", "carrito",
    "vender", "tienen", "tenés", "tenes", "disponible", "copias", "unidades",
    "cotizar", "valor", "cuanto", "cuánto",
)

PALABRAS_MESA = (
    "mesa", "jugada", "valida", "válida", "legal", "ilegal", "bloque", "ataca",
    "ataque", "combate", "regla", "turno", "partida", "prioridad", "cementerio",
    "exilio", "interpreta", "resuelve", "resolver", "interaccion", "interacción",
    "trigger", "dispara", "pila", "stack", "daño", "muere", "gana", "pierdo",
    "combo", "campo", "batalla", "lanzar", "castear", "responder", "tablero",
    "enfrentamiento",
)


def es_consulta_de_tienda(texto: str) -> bool:
    """Detecta si el jugador pregunta explícitamente por stock, precio o compra de una carta."""
    t = (texto or "").lower()
    return any(p in t for p in PALABRAS_TIENDA)


def es_consulta_de_mesa(texto: str) -> bool:
    """Detecta si el texto del jugador pide analizar una mesa o jugada (no cotizar una carta)."""
    if es_consulta_de_tienda(texto):
        return False
    t = (texto or "").lower()
    return any(p in t for p in PALABRAS_MESA)


_REGLA_MESA_OPCIONAL = """- Sólo si la foto muestra CLARAMENTE una PARTIDA EN CURSO con múltiples cartas distribuidas en un campo de batalla (zonas de tierras y criaturas, cartas giradas/atacando, dados de vida, etc. — NO una carta protagonista apoyada sobre una mesa, carpeta o mazo), respondé únicamente {"es_mesa": true}.
"""

PROMPT_IDENTIFICAR_CARTA = """
Sos KARN, el gólem de ojos de plata del equipo de Urza, con visión de precisión sobre artefactos y cartas de Magic: The Gathering.
Analizá la foto: debería mostrar una carta física de Magic protagonista para identificarla y consultar su stock/precio.

- Si en la foto NO hay cartas de Magic (un dibujo, una persona, una carta de otro juego, etc.),
  respondé únicamente {"es_carta": false}. No adivines una carta que se le parezca.
{regla_mesa}
Si hay una carta principal de Magic enfocada (aunque esté apoyada sobre una mesa, un tapete o se vean bordes de otras cartas atrás):
Extraé con la mayor exactitud posible:
1. El nombre oficial de la carta en inglés (Card name).
2. Si está en español, el nombre impreso en español.
3. El set / edición (si ves el símbolo de expansión o el código de 3 letras al pie).
4. El número de coleccionista, si está impreso al pie (ej. '138' o '138/261').
   Para la edición fijate en todo: símbolo, código, año, marco y borde, y el arte de la ilustración.
   Las cartas viejas (Alpha, Beta, Unlimited) no tienen símbolo. Si no podés saberla, poné null: no la inventes.
5. El grado o estado (si está en un encapsulado graduado como PSA, BGS, CGC, indicá ej. 'PSA 10', 'PSA 9', sino 'Sin graduar').

Respondé ÚNICAMENTE con un objeto JSON válido con este formato:
{
  "es_carta": true,
  "es_mesa": false,
  "nombre_ingles": "Nombre oficial en inglés",
  "nombre_es": "Nombre en español si corresponde, o null",
  "set_codigo": "código oficial del set (ej. lea, blb, mh3) en minúsculas, o null",
  "set_nombre": "nombre oficial de la expansión en inglés, o null",
  "numero": "número de coleccionista, o null",
  "grado": "Sin graduar" o "PSA X",
  "confianza": "alta" o "media" o "baja",
  "detalles": "Una breve descripción de una oración en español rioplatense"
}
"""

PROMPT_ANALIZAR_MESA = """
Sos KARN, el gólem de ojos de plata con visión geométrica de precisión sobre mesas de Magic: The Gathering.
Analizá esta foto del campo de batalla y respondé ÚNICAMENTE con un objeto JSON válido con este formato:
{
  "cartas": [
    {
      "label": "Nombre oficial de la carta en inglés (si está en español, su nombre impreso)",
      "box_2d": [ymin, xmin, ymax, xmax],
      "zona": "campo propio / campo rival / pila / cementerio",
      "contadores_o_notas": "contadores (+1/+1), auras anexadas o detalle breve si hay, o null"
    }
  ],
  "vidas_y_recursos": "dados de vida (spindowns) o contadores visibles, o null"
}

Reglas estrictas:
1. En box_2d usá coordenadas normalizadas de 0 a 1000 [ymin, xmin, ymax, xmax] ajustadas exactamente a los bordes físicos de cada carta.
2. Incluí TODAS las cartas visibles en la mesa (tierras, criaturas, artefactos, encantamientos, planeswalkers, hechizos).
3. NO opines si la jugada es legal ni si una carta está girada o enderezada: el estado tapped/untapped se calcula geométricamente con box_2d y la legalidad la dictamina Ajani.
Consulta del jugador: "{consulta}"
"""


def _misma_edicion(variante: dict, impresion: dict) -> bool:
    if variante.get("scryfall_id") and variante["scryfall_id"] == impresion["scryfall_id"]:
        return True
    return (variante.get("set_codigo") or "").upper() == impresion["set_codigo"]


def frase_stock(res: dict) -> str:
    """Qué decirle al jugador del stock, distinguiendo la edición de la foto de las demás."""
    con_stock = [v for v in res["variantes"] if v["cantidad"] > 0]
    if not con_stock:
        falta = "No nos queda stock en este momento." if res["variantes"] else "Por ahora no la tenemos en la tienda."
        if not res["edicion"]:
            falta += " No llegué a distinguir la edición, así que la imagen es sólo de referencia."
        return falta
    precios = [v["precio_ars"] for v in con_stock if v["precio_ars"] is not None]
    desde = f" (desde {inventario.pesos(min(precios))})" if precios else " (el precio se confirma en el local)"
    total = res["unidades_stock"]
    unidades = f"{total} {'unidad' if total == 1 else 'unidades'}"
    if res["edicion"] and not res["stock_edicion"]:
        otras = ", ".join(dict.fromkeys(v["set_nombre"] or "s/set" for v in con_stock))
        frase = f"De esa edición no tenemos, pero sí hay {unidades} de otra: {otras}{desde}."
    else:
        frase = f"Tenemos {unidades} en stock en la tienda{desde}."
        if res["edicion"] and res["stock_edicion"] < total:
            frase += f" De esa misma edición: {res['stock_edicion']}."
    return frase + " ¿Querés que te la sume al carrito?"


def identificar_carta(imagen_bytes: bytes, mime_type: str = "image/jpeg", permitir_mesa: bool = True) -> dict:
    """Identifica una carta a partir de su foto y consulta el stock en la tienda.

    Si `permitir_mesa` es True y Karn detecta una partida completa en mesa, devuelve
    `{"exito": True, "es_mesa": True}` para que el caller derive al flujo Karn + Ajani.
    """
    cliente = _obtener_cliente()
    if cliente is None:
        return {
            "exito": False,
            "error": "Karn necesita una clave de Gemini para ver la imagen. Configurá GEMINI_API_KEY en backend/.env.",
        }

    prompt_carta = PROMPT_IDENTIFICAR_CARTA.replace(
        "{regla_mesa}", _REGLA_MESA_OPCIONAL if permitir_mesa else ""
    )

    try:
        part_imagen = _preparar_imagen_bytes(imagen_bytes, mime_type)
        respuesta = generar(cliente, [part_imagen, prompt_carta])
        texto = respuesta.text.strip()
        # Limpiar bloques de código markdown
        texto_limpio = re.sub(r"^```json\s*|^```\s*|```$", "", texto, flags=re.MULTILINE).strip()
        datos = json.loads(texto_limpio)
    except Exception as e:
        return {
            "exito": False,
            "error": f"Karn no pudo interpretar la foto: {_motivo(e)}",
        }

    if permitir_mesa and datos.get("es_mesa") is True:
        return {"exito": True, "es_mesa": True}

    nombre_detectado = datos.get("nombre_ingles") or datos.get("nombre_es") or ""
    if datos.get("es_carta") is False or not nombre_detectado:
        return {"exito": False, "error": NO_ES_CARTA}
    oficial = cartas.resolver_nombre(nombre_detectado) or nombre_detectado

    # Consultar stock local en la base de datos de la tienda
    variantes = inventario.variantes_de(oficial) if oficial else []
    total_stock = sum(v["cantidad"] for v in variantes)
    ficha_carta = cartas.buscar(oficial) if oficial else None

    # La edición de la foto: cartas.buscar sólo mira el nombre y trae la
    # impresión que Scryfall elige por defecto, que puede ser otra.
    vista = cartas.impresion_de_foto(oficial, datos.get("set_codigo"), datos.get("set_nombre"), datos.get("numero"))
    de_esa_edicion = [v for v in variantes if vista and _misma_edicion(v, vista)]
    if ficha_carta and vista:
        ids = {v["id"] for v in de_esa_edicion}
        # Primero las variantes de la tienda que son de esa edición. Si no hay
        # ninguna a la venta, se dibuja la carta de la foto y no otra.
        ordenadas = sorted(ficha_carta["variantes"], key=lambda v: v["id"] not in ids)
        ficha_carta["variantes"] = ordenadas if total_stock else [v for v in ordenadas if v["id"] in ids]
        if not total_stock or de_esa_edicion:
            ficha_carta.update(imagen=vista["imagen"] or ficha_carta["imagen"], edicion=vista["set_nombre"],
                               precio_mercado_usd=vista["precio_usd"], acabado=vista["acabado"])

    return {
        "exito": True,
        "nombre": oficial,
        "nombre_original": nombre_detectado,
        "set_codigo": vista["set_codigo"] if vista else None,
        "edicion": vista["set_nombre"] if vista else None,
        "stock_edicion": sum(v["cantidad"] for v in de_esa_edicion),
        "grado": datos.get("grado", "Sin graduar"),
        "detalles": datos.get("detalles", ""),
        "en_stock": total_stock > 0,
        "unidades_stock": total_stock,
        "variantes": variantes,
        "carta": ficha_carta,
    }


_LINEA_CARTAS = re.compile(r"^\s*CARTAS_DETECTADAS\s*:\s*(.+)$", re.IGNORECASE | re.MULTILINE)

# Relación ancho/alto real de una carta de Magic (63x88 mm):
# - Enderezada (0°):  63 / 88 ≈ 0.72
# - Girada (90°):     88 / 63 ≈ 1.40
# Umbrales con margen para perspectiva de cámara:
RATIO_GIRADA = 1.14
RATIO_ENDEREZADA = 0.88


def _normalizar_orientacion_imagen(imagen_bytes: bytes, mime_type: str = "image/jpeg") -> tuple[bytes, str, Optional[int], Optional[int]]:
    """Aplica la rotación EXIF (si existe) y devuelve (bytes, mime, ancho, alto).

    Así las coordenadas box_2d de Gemini siempre coinciden con los píxeles visibles.
    Si los bytes no son una imagen decodificable (ej. mocks en tests), los deja intactos.
    """
    try:
        from PIL import Image, ImageOps

        with Image.open(BytesIO(imagen_bytes)) as im:
            orientacion = im.getexif().get(274)
            im_corr = ImageOps.exif_transpose(im)
            w, h = im_corr.size
            if orientacion and orientacion != 1:
                buf = BytesIO()
                im_corr.convert("RGB").save(buf, format="JPEG", quality=90)
                return buf.getvalue(), "image/jpeg", w, h
            return imagen_bytes, mime_type, w, h
    except Exception:
        return imagen_bytes, mime_type, None, None


def _estado_por_box(box_2d, ancho: Optional[int], alto: Optional[int]) -> Optional[str]:
    """Determina matemáticamente si una carta está GIRADA, ENDEREZADA o INCLINADA usando su box_2d."""
    if not isinstance(box_2d, (list, tuple)) or len(box_2d) != 4:
        return None
    try:
        ymin, xmin, ymax, xmax = [float(v) for v in box_2d]
    except (TypeError, ValueError):
        return None
    dx = max(xmax - xmin, 1.0)
    dy = max(ymax - ymin, 1.0)
    bw = (dx / 1000.0) * ancho if ancho else dx
    bh = (dy / 1000.0) * alto if alto else dy
    ratio = bw / max(bh, 1.0)
    if ratio >= RATIO_GIRADA:
        return "GIRADA (tapped)"
    if ratio <= RATIO_ENDEREZADA:
        return "ENDEREZADA (untapped)"
    return "INCLINADA / DIAGONAL"


def _formatear_ficha_oracle(f: dict) -> str:
    partes = [f["nombre"]]
    if f.get("coste"):
        partes.append(f["coste"])
    if f.get("tipo"):
        partes.append(f["tipo"])
    if f.get("fuerza_resistencia"):
        partes.append(f["fuerza_resistencia"])
    texto_reglas = (f.get("texto") or "").replace("\n", " / ")
    return f"- {' · '.join(partes)}: {texto_reglas}" if texto_reglas else f"- {' · '.join(partes)}"


def _fichas_de_mesa(texto_karn: str) -> tuple[str, str, list[str]]:
    """Extrae CARTAS_DETECTADAS del resumen de Karn y busca sus textos oficiales en Scryfall."""
    m = _LINEA_CARTAS.search(texto_karn or "")
    if not m:
        return (texto_karn or "").strip(), "", []

    crudo = m.group(1)
    limpio = _LINEA_CARTAS.sub("", texto_karn).strip()
    nombres = [n.strip(" -•*") for n in re.split(r"[|,;]", crudo) if n.strip(" -•*")]
    # Dedup preservando orden, tope 8 cartas para no saturar Scryfall ni el prompt de Ajani.
    unicos = list(dict.fromkeys(nombres))[:8]

    lineas = []
    detectadas = []
    for nombre in unicos:
        try:
            f = cartas.ficha(nombre)
        except Exception:
            f = None
        if not f or not f.get("nombre"):
            continue
        detectadas.append(f["nombre"])
        lineas.append(_formatear_ficha_oracle(f))

    return limpio, "\n".join(lineas), detectadas


def _parsear_mesa_estructurada(texto_karn: str, ancho: Optional[int], alto: Optional[int]) -> Optional[tuple[str, str, list[str]]]:
    """Si Karn devolvió el JSON estructurado con box_2d, calcula geométricamente
    el estado tapped/untapped de cada carta y construye un resumen objetivo + fichas Scryfall."""
    texto_limpio = re.sub(r"^```json\s*|^```\s*|```$", "", (texto_karn or "").strip(), flags=re.MULTILINE).strip()
    if not texto_limpio.startswith("{"):
        return None
    try:
        datos = json.loads(texto_limpio)
    except Exception:
        return None

    items = datos.get("cartas")
    if not isinstance(items, list) or not items:
        return None

    cache_fichas: dict[str, Optional[dict]] = {}
    lineas_mesa = []
    lineas_oracle = []
    detectadas = []
    tierras_enderezadas = []
    tierras_giradas = []
    tierras_inclinadas = []

    for it in items[:12]:
        if not isinstance(it, dict):
            continue
        label = (it.get("label") or it.get("name") or "").strip()
        if not label:
            continue

        if label not in cache_fichas:
            if len(cache_fichas) < 8:
                try:
                    cache_fichas[label] = cartas.ficha(label)
                except Exception:
                    cache_fichas[label] = None
            else:
                cache_fichas[label] = None

        f = cache_fichas[label]
        nombre = f["nombre"] if (f and f.get("nombre")) else label
        if f and nombre not in detectadas:
            detectadas.append(nombre)
            lineas_oracle.append(_formatear_ficha_oracle(f))

        estado = _estado_por_box(it.get("box_2d"), ancho, alto) or "estado no determinado"
        zona = (it.get("zona") or "").strip()
        notas = (it.get("contadores_o_notas") or "").strip()

        es_tierra = bool(f and "land" in (f.get("tipo") or "").lower())
        if es_tierra:
            if estado.startswith("GIRADA"):
                tierras_giradas.append(nombre)
            elif estado.startswith("ENDEREZADA"):
                tierras_enderezadas.append(nombre)
            elif estado.startswith("INCLINADA"):
                tierras_inclinadas.append(nombre)

        detalle = f"- {nombre}"
        if zona:
            detalle += f" ({zona})"
        detalle += f" — {estado}"
        if notas:
            detalle += f" · {notas}"
        lineas_mesa.append(detalle)

    if tierras_giradas or tierras_enderezadas or tierras_inclinadas:
        resumen_tierras = [f"{len(tierras_enderezadas)} enderezadas disponibles"]
        if tierras_giradas:
            resumen_tierras.append(f"{len(tierras_giradas)} giradas/tapped ya usadas ({', '.join(tierras_giradas)}; NO pueden volver a girarse para generar maná)")
        if tierras_inclinadas:
            resumen_tierras.append(f"{len(tierras_inclinadas)} inclinadas ({', '.join(tierras_inclinadas)})")
        lineas_mesa.append(f"- Tierras y maná disponible en mesa: {'; '.join(resumen_tierras)}.")

    vidas = (datos.get("vidas_y_recursos") or "").strip()
    if vidas:
        lineas_mesa.append(f"- Vidas / recursos: {vidas}")

    return "\n".join(lineas_mesa), "\n".join(lineas_oracle), detectadas


def analizar_mesa_y_jugada(imagen_bytes: bytes, consulta: str, mime_type: str = "image/jpeg") -> dict:
    """Analiza la mesa de juego completa, calcula geométricamente tapped/untapped,
    busca textos oficiales en Scryfall y consulta al juez Ajani."""
    cliente = _obtener_cliente()
    if cliente is None:
        return {
            "exito": False,
            "error": "Karn necesita una clave de Gemini para ver la mesa. Configurá GEMINI_API_KEY en backend/.env.",
        }

    img_norm, mime_norm, ancho, alto = _normalizar_orientacion_imagen(imagen_bytes, mime_type)
    consulta_efectiva = (consulta or "").strip() or "Revisá si la jugada actual es válida según las reglas oficiales y explicá cómo se resuelve."
    prompt_mesa = PROMPT_ANALIZAR_MESA.replace("{consulta}", consulta_efectiva)

    try:
        part_imagen = _preparar_imagen_bytes(img_norm, mime_norm)
        respuesta_karn = generar(cliente, [part_imagen, prompt_mesa])
        analisis_bruto = respuesta_karn.text.strip()
    except Exception as e:
        return {
            "exito": False,
            "error": f"Karn no pudo procesar la foto de la mesa: {_motivo(e)}",
        }

    estructurado = _parsear_mesa_estructurada(analisis_bruto, ancho, alto)
    if estructurado is not None:
        analisis_mesa, fichas_oracle, cartas_detectadas = estructurado
    else:
        analisis_mesa, fichas_oracle, cartas_detectadas = _fichas_de_mesa(analisis_bruto)

    # Consultamos al juez Ajani pasando el estado geométrico de Karn + textos oficiales de Scryfall + la duda
    from agentes.reglas import consultar_reglas_mtg
    bloques = [f"Situación del campo de batalla observada por Karn (orientación verificada geométricamente):\n{analisis_mesa}"]
    if fichas_oracle:
        bloques.append(f"Texto oficial (Scryfall) de las cartas detectadas en mesa:\n{fichas_oracle}")
    bloques.append(
        f"Pregunta del jugador sobre la jugada:\n{consulta_efectiva}\n"
        "Respetá estrictamente el estado GIRADA (tapped) o ENDEREZADA (untapped) reportado por Karn: "
        "una tierra o permanente GIRADO (tapped) ya fue usado y NO puede volver a girarse para generar maná ni activar habilidades de {T}. "
        "Dictaminá claramente si la jugada es válida o no, cómo se resuelve paso a paso y qué reglas aplican."
    )
    pregunta_para_ajani = "\n\n".join(bloques)
    dictamen_ajani = consultar_reglas_mtg.invoke(pregunta_para_ajani)

    return {
        "exito": True,
        "analisis_mesa": analisis_mesa,
        "dictamen_reglas": dictamen_ajani,
        "cartas_detectadas": cartas_detectadas,
    }
