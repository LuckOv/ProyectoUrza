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


PROMPT_IDENTIFICAR_CARTA = """
Sos KARN, el gólem de ojos de plata del equipo de Urza, con visión de precisión sobre artefactos y cartas de Magic: The Gathering.
Analizá la foto: debería mostrar una carta física de Magic.

Si en la foto NO hay una carta de Magic (un dibujo, una persona, una carta de otro juego, etc.),
respondé únicamente {"es_carta": false}. No adivines una carta que se le parezca.

Si hay una carta de Magic:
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
Sos KARN, el gólem de ojos de plata. Poseés una vista panorámica y analítica del campo de batalla de Magic: The Gathering.
Analizá esta foto de la mesa de juego (partida en curso).

Identificá:
1. Permanentes en juego: tierras, criaturas, artefactos, encantamientos y planeswalkers visibles de cada jugador.
2. Estado de los permanentes: cuáles están enderezados (untapped) y cuáles girados (tapped / 90 grados).
3. Modificadores y contadores visibles: fichas (+1/+1), auras anexadas, cartas atacando o bloqueando.
4. Recursos y vida: dados de 20 caras (spindowns) o contadores de vidas si son legibles.

Consulta del jugador sobre la jugada: "{consulta}".

Devolvé un resumen técnico, claro y estructurado en español rioplatense describiendo la situación de la mesa para que el juez de reglas Ajani pueda dictaminar la legalidad de la jugada.
Escribí en texto simple, con guiones para las listas: sin títulos con # ni tablas.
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


def identificar_carta(imagen_bytes: bytes, mime_type: str = "image/jpeg") -> dict:
    """Identifica una carta a partir de su foto y consulta el stock en la tienda."""
    cliente = _obtener_cliente()
    if cliente is None:
        return {
            "exito": False,
            "error": "Karn necesita una clave de Gemini para ver la imagen. Configurá GEMINI_API_KEY en backend/.env.",
        }

    try:
        part_imagen = _preparar_imagen_bytes(imagen_bytes, mime_type)
        respuesta = generar(cliente, [part_imagen, PROMPT_IDENTIFICAR_CARTA])
        texto = respuesta.text.strip()
        # Limpiar bloques de código markdown
        texto_limpio = re.sub(r"^```json\s*|^```\s*|```$", "", texto, flags=re.MULTILINE).strip()
        datos = json.loads(texto_limpio)
    except Exception as e:
        return {
            "exito": False,
            "error": f"Karn no pudo interpretar la foto: {_motivo(e)}",
        }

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


def analizar_mesa_y_jugada(imagen_bytes: bytes, consulta: str, mime_type: str = "image/jpeg") -> dict:
    """Analiza la mesa de juego completa y consulta las reglas oficiales con Ajani."""
    cliente = _obtener_cliente()
    if cliente is None:
        return {
            "exito": False,
            "error": "Karn necesita una clave de Gemini para ver la mesa. Configurá GEMINI_API_KEY en backend/.env.",
        }

    prompt_mesa = PROMPT_ANALIZAR_MESA.format(consulta=consulta or "Revisá si la jugada actual es válida y qué opciones hay.")

    try:
        part_imagen = _preparar_imagen_bytes(imagen_bytes, mime_type)
        respuesta_karn = generar(cliente, [part_imagen, prompt_mesa])
        analisis_mesa = respuesta_karn.text.strip()
    except Exception as e:
        return {
            "exito": False,
            "error": f"Karn no pudo procesar la foto de la mesa: {_motivo(e)}",
        }

    # Ahora consultamos al juez Ajani pasando el estado de la mesa + la duda del jugador
    from agentes.reglas import consultar_reglas_mtg
    pregunta_para_ajani = (
        f"Situación del campo de batalla observada por Karn:\n{analisis_mesa}\n\n"
        f"Pregunta del jugador sobre la jugada:\n{consulta}"
    )
    dictamen_ajani = consultar_reglas_mtg.invoke(pregunta_para_ajani)

    return {
        "exito": True,
        "analisis_mesa": analisis_mesa,
        "dictamen_reglas": dictamen_ajani,
    }
