"""Todo lo que viene de Scryfall: nombres, fichas, imágenes e impresiones.

Separado de tools.py a propósito. Aquello es lo que usa el agente para
razonar; esto es lo que necesitan el frontend del cliente (dibujar la carta)
y el panel del vendedor (buscar una carta para darla de alta).

El stock y los precios de la tienda NO salen de acá sino de inventario.py.
"""

import time
import unicodedata
import urllib.parse

import requests

HEADERS = {
    "User-Agent": "UrzaBot/1.0 (ProyectoEstudiantilISFT197)",
    "Accept": "application/json",
}

# Scryfall se consulta muchas veces por la misma carta durante una charla.
# Guardar lo que ya vino evita repetir el pedido y respeta su límite de uso.
_cache = {}
_nombres = {}
_pool_standard = {"total": None, "cuando": 0.0}


# Scryfall corta (429) si se le pide muy seguido, y para una sola carta hacemos
# varios pedidos, a veces el mismo dos veces. Por eso las respuestas se guardan
# unos minutos y, si corta, se prueba una vez más después de una pausa.
_respuestas = {}              # url -> (cuándo, datos)
GUARDAR_SEGUNDOS = 600
MAX_GUARDADAS = 300
PAUSA_429 = 0.8


def _pedir(url):
    """GET a Scryfall. None si no responde, no es 200 o la respuesta no es JSON."""
    cuando, datos = _respuestas.get(url, (0, None))
    if datos is not None and time.monotonic() - cuando < GUARDAR_SEGUNDOS:
        return datos
    try:
        r = requests.get(url, headers=HEADERS, timeout=8)
        if r.status_code == 429:
            time.sleep(PAUSA_429)
            r = requests.get(url, headers=HEADERS, timeout=8)
        if r.status_code != 200:
            return None
        datos = r.json()
    except (requests.RequestException, ValueError):
        return None
    if len(_respuestas) >= MAX_GUARDADAS:
        _respuestas.clear()
    _respuestas[url] = (time.monotonic(), datos)
    return datos


def resolver_nombre(nombre: str):
    """Traduce cualquier forma de escribir una carta al nombre oficial en inglés.

    Sirve para tres cosas a la vez: nombres en español ("Elfos de Llanowar"),
    errores de tipeo ("Lanowar Elfs") y nombres a los que les falta la
    puntuación ("Maha Its Feathers Night"). Devuelve None si no la encuentra.

    El orden importa. Primero el nombre exacto en inglés, que es el caso
    común y el más barato. Después la búsqueda multilingüe, que es la que
    entiende el español. La difusa va última porque es la que más se
    equivoca: ante un nombre en español devuelve cualquier cosa parecida.
    """
    limpio = (nombre or "").strip()
    if not limpio:
        return None
    clave = limpio.lower()
    if clave in _nombres:
        return _nombres[clave]

    cod = urllib.parse.quote(limpio)

    datos = _pedir(f"https://api.scryfall.com/cards/named?exact={cod}")

    if not datos:
        # include_multilingual hace que Scryfall mire también los nombres
        # impresos en otros idiomas, no sólo el oracle en inglés.
        busqueda = _pedir(
            f"https://api.scryfall.com/cards/search?q={cod}"
            "&include_multilingual=true&unique=cards&order=released"
        )
        if busqueda and busqueda.get("data"):
            datos = busqueda["data"][0]

    if not datos:
        datos = _pedir(f"https://api.scryfall.com/cards/named?fuzzy={cod}")

    oficial = datos.get("name") if datos else None
    # Sólo se guardan los aciertos: si Scryfall no respondió (sin red), la
    # próxima vez se vuelve a intentar.
    if oficial:
        _nombres[clave] = oficial
    return oficial


def _plano(texto: str) -> str:
    """Deja el nombre comparable: sin acentos, sin puntuación y en minúsculas.

    Así 'Maha, Its Feathers Night' del catálogo matchea con una fila que
    quedó escrita sin la coma.
    """
    sin_acentos = unicodedata.normalize("NFKD", str(texto))
    sin_acentos = "".join(c for c in sin_acentos if not unicodedata.combining(c))
    limpio = "".join(c for c in sin_acentos.lower() if c.isalnum() or c.isspace())
    return " ".join(limpio.split())   # colapsa los espacios repetidos


def _imagen(datos: dict, tamano: str = "normal"):
    """Saca la imagen del frente, contemplando las cartas de doble cara.

    En las de doble cara, Scryfall no trae image_uris arriba sino un
    card_faces con una entrada por cara. Tomamos la primera.
    """
    if datos.get("image_uris"):
        return datos["image_uris"].get(tamano) or datos["image_uris"].get("large")
    for cara in datos.get("card_faces") or []:
        if cara.get("image_uris"):
            return cara["image_uris"].get(tamano) or cara["image_uris"].get("large")
    return None


def stock_de(nombre: str):
    """Cuántas copias hay en la tienda. Devuelve (cantidad, edición) o (None, None).

    Suma todas las variantes (sets y grados) de la carta.
    """
    from tienda import inventario   # import tardío: inventario también usa este módulo
    return inventario.stock_total(nombre)


def version_es(nombre_oficial: str):
    """Trae la impresión en español de una carta, si existe.

    Scryfall guarda cada idioma como una impresión aparte. En esas
    impresiones el nombre, el tipo y el texto traducidos vienen en los
    campos printed_*, mientras que name y type_line siguen en inglés.
    """
    cod = urllib.parse.quote(f'!"{nombre_oficial}" lang:es')
    datos = _pedir(
        f"https://api.scryfall.com/cards/search?q={cod}"
        "&include_multilingual=true&unique=prints"
    )
    if not datos or not datos.get("data"):
        return {}
    carta = datos["data"][0]
    caras = carta.get("card_faces") or []
    if not carta.get("printed_name") and caras:
        carta = {**carta, **caras[0]}
    return {
        "nombre_es": carta.get("printed_name"),
        "tipo_es": carta.get("printed_type_line"),
        "texto_es": carta.get("printed_text"),
    }


def ficha(nombre: str):
    """Todo lo que se sabe de una carta, para que el agente no invente nada.

    Devuelve None si Scryfall no la conoce. Incluye la versión en español
    cuando la carta llegó a imprimirse en ese idioma.
    """
    oficial = resolver_nombre(nombre)
    if not oficial:
        return None

    datos = _pedir(f"https://api.scryfall.com/cards/named?exact={urllib.parse.quote(oficial)}")
    if not datos:
        return None

    cara = datos
    caras = datos.get("card_faces") or []
    if not datos.get("type_line") and caras:
        cara = caras[0]

    legal_en = [f for f, e in (datos.get("legalities") or {}).items() if e == "legal"]
    cantidad, edicion_tienda = stock_de(oficial)
    precios = datos.get("prices") or {}

    resultado = {
        "nombre": datos.get("name"),
        "coste": cara.get("mana_cost") or datos.get("mana_cost"),
        "valor_maná": datos.get("cmc"),
        "tipo": cara.get("type_line") or datos.get("type_line"),
        "colores": datos.get("colors") or datos.get("color_identity"),
        "texto": cara.get("oracle_text") or datos.get("oracle_text"),
        "fuerza_resistencia": (
            f"{cara.get('power')}/{cara.get('toughness')}" if cara.get("power") else None
        ),
        "rareza": datos.get("rarity"),
        "edicion": datos.get("set_name"),
        "legal_en": legal_en,
        "precio_eur": precios.get("eur"),
        "en_stock": cantidad,
        "edicion_tienda": edicion_tienda,
    }
    resultado.update(version_es(oficial))
    return resultado


# --- acabado (foil) ------------------------------------------------------------
# Scryfall dice en qué acabados salió cada impresión ("finishes": nonfoil, foil,
# etched, glossy). La tienda no registra si su copia es foil, así que la carta
# se muestra foil sólo cuando esa impresión existe ÚNICAMENTE en foil.
_acabados: dict = {}   # scryfall_id -> "normal" | "foil" | "etched"


def acabado_de(datos: dict) -> str:
    acabados = datos.get("finishes") or []
    if not acabados or "nonfoil" in acabados:
        return "normal"
    if "etched" in acabados:
        return "etched"
    if "foil" in acabados:
        return "foil"
    return "normal"            # sólo "glossy": no es foil


def acabados_de(scryfall_ids: list) -> dict:
    """Acabado de varias impresiones (con caché; de a 75 por pedido a Scryfall)."""
    faltan = [i for i in dict.fromkeys(scryfall_ids) if i and i not in _acabados]
    for desde in range(0, len(faltan), 75):
        tanda = faltan[desde:desde + 75]
        try:
            r = requests.post(
                "https://api.scryfall.com/cards/collection",
                json={"identifiers": [{"id": i} for i in tanda]},
                headers=HEADERS, timeout=10,
            )
            datos = r.json() if r.status_code == 200 else {}
        except (requests.RequestException, ValueError):
            datos = {}                 # sin red: se reintenta la próxima vez
        for c in datos.get("data", []):
            _acabados[c.get("id")] = acabado_de(c)
    return {i: _acabados.get(i, "normal") for i in scryfall_ids if i}


def buscar(nombre: str):
    """Datos de una carta para dibujarla en el chat, o None si Scryfall no la conoce.

    Lo de Scryfall (imagen, tipo) se cachea; el stock y el precio de la
    tienda se releen siempre, porque cambian con cada venta o edición.
    """
    from tienda import inventario

    clave = (nombre or "").strip().lower()
    if not clave:
        return None

    base = _cache.get(clave)
    if base is None:
        oficial = resolver_nombre(nombre)
        if not oficial:
            return None
        datos = _pedir(f"https://api.scryfall.com/cards/named?exact={urllib.parse.quote(oficial)}")
        if not datos:
            return None
        precios = datos.get("prices") or {}
        base = {
            "nombre": datos.get("name"),
            "imagen": _imagen(datos),
            "edicion_scryfall": datos.get("set_name"),
            "precio_mercado_usd": precios.get("usd"),
            "tipo": datos.get("type_line"),
            "texto": datos.get("oracle_text"),
            "scryfall": datos.get("scryfall_uri"),
            "acabado": acabado_de(datos),
        }
        _cache[clave] = base

    variantes = inventario.variantes_de(base["nombre"])
    acabados = acabados_de([v.get("scryfall_id") for v in variantes])
    for v in variantes:
        v["acabado"] = acabados.get(v.get("scryfall_id"), "normal")
    con_stock = [v for v in variantes if v["cantidad"] > 0]
    primera = (con_stock or variantes or [None])[0]

    return {
        **base,
        # Si la tienda la tiene, se muestra la imagen de la impresión que vende.
        "imagen": (primera or {}).get("imagen") or base["imagen"],
        "edicion": (primera or {}).get("set_nombre") or base["edicion_scryfall"],
        "en_stock": sum(v["cantidad"] for v in variantes) if variantes else None,
        # Las variantes sin precio cargado no cuentan (compararlas con None rompía).
        "precio_ars": min((v["precio_ars"] for v in con_stock if v["precio_ars"] is not None), default=None),
        "variantes": variantes,
    }


# --- para el panel del vendedor ---------------------------------------------

def colores_de(datos: dict) -> str:
    """Colores de una carta en letras WUBRG ("" = incolora), sumando caras e identidad."""
    colores = set(datos.get("colors") or [])
    for cara in datos.get("card_faces") or []:
        colores |= set(cara.get("colors") or [])
    colores |= set(datos.get("color_identity") or [])
    return "".join(c for c in "WUBRG" if c in colores)


def precios_actuales(scryfall_ids: list) -> dict:
    """Precio de mercado (US$) y colores de muchas cartas, de a 75 por pedido.

    Usa /cards/collection de Scryfall, que acepta hasta 75 ids por llamada.
    Devuelve {scryfall_id: {"precio_usd", "colores"}}.
    """
    resultado = {}
    ids = [i for i in dict.fromkeys(scryfall_ids) if i]
    for desde in range(0, len(ids), 75):
        tanda = ids[desde:desde + 75]
        try:
            r = requests.post(
                "https://api.scryfall.com/cards/collection",
                json={"identifiers": [{"id": i} for i in tanda]},
                headers=HEADERS, timeout=15,
            )
            datos = r.json() if r.status_code == 200 else {}
        except (requests.RequestException, ValueError):
            datos = {}
        for c in datos.get("data", []):
            precios = c.get("prices") or {}
            usd = precios.get("usd") or precios.get("usd_foil") or precios.get("usd_etched")
            resultado[c.get("id")] = {"precio_usd": float(usd) if usd else None, "colores": colores_de(c)}
        time.sleep(0.1)   # Scryfall pide no más de 10 pedidos por segundo
    return resultado


def _impresion(datos: dict) -> dict:
    """Una impresión de Scryfall reducida a lo que guarda el inventario."""
    precios = datos.get("prices") or {}
    usd = precios.get("usd") or precios.get("usd_foil") or precios.get("usd_etched")
    return {
        "scryfall_id": datos.get("id"),
        "nombre": datos.get("name"),
        "set_codigo": (datos.get("set") or "").upper(),
        "set_nombre": datos.get("set_name"),
        "numero": datos.get("collector_number"),
        "rareza": datos.get("rarity"),
        "imagen": _imagen(datos),
        "imagen_chica": _imagen(datos, "small"),
        "precio_usd": float(usd) if usd else None,
        "fecha": datos.get("released_at"),
        "legal_standard": (datos.get("legalities") or {}).get("standard") == "legal",
        "colores": colores_de(datos),
        "acabado": acabado_de(datos),
    }


def autocompletar(texto: str) -> list:
    """Nombres de cartas que empiezan o se parecen a lo tipeado.

    El autocompletado de Scryfall sólo conoce nombres en inglés; si no
    encuentra nada, se prueba con la búsqueda multilingüe para que también
    funcione "Elfos de Llanowar".
    """
    texto = (texto or "").strip()
    if len(texto) < 2:
        return []
    datos = _pedir(f"https://api.scryfall.com/cards/autocomplete?q={urllib.parse.quote(texto)}")
    nombres = (datos or {}).get("data") or []
    if nombres:
        return nombres[:15]

    busqueda = _pedir(
        f"https://api.scryfall.com/cards/search?q={urllib.parse.quote(texto)}"
        "&include_multilingual=true&unique=cards&order=name"
    )
    vistos = []
    for c in (busqueda or {}).get("data", [])[:15]:
        if c.get("name") not in vistos:
            vistos.append(c.get("name"))
    return vistos


def cartas_con_nombre(texto: str) -> list:
    """Todas las cartas cuyo nombre contiene lo escrito ("colossus" → Colossus
    Hammer, Colossus of Akros...), una por carta, ordenadas por nombre.

    Es lo que usa "Agregar carta" cuando se aprieta Enter sin elegir de la
    lista. Si no hay ninguna (porque está en español o mal escrita), se
    resuelve como en el chat y se devuelve esa sola carta.
    """
    texto = (texto or "").strip()
    if len(texto) < 2:
        return []
    consulta = urllib.parse.quote(f'name:"{texto.replace(chr(34), "")}"')
    datos = _pedir(f"https://api.scryfall.com/cards/search?q={consulta}&unique=cards&order=name")
    resultado = [
        {"nombre": c.get("name"), "imagen": _imagen(c, "small"), "tipo": c.get("type_line")}
        for c in (datos or {}).get("data", [])
    ]
    if not resultado:
        oficial = resolver_nombre(texto)
        if oficial:
            resultado = [{"nombre": oficial, "imagen": None, "tipo": None}]
    return resultado


def impresiones(nombre: str) -> list:
    """Todas las impresiones de una carta (una por set/número), de la más nueva a la más vieja."""
    cod = urllib.parse.quote(f'!"{nombre}"')
    datos = _pedir(
        f"https://api.scryfall.com/cards/search?q={cod}&unique=prints&order=released&dir=desc"
    )
    return [_impresion(c) for c in (datos or {}).get("data", [])]


def impresion_de_foto(nombre: str, set_codigo=None, set_nombre=None, numero=None):
    """La impresión exacta que Karn vio en una foto, o None si no se puede saber cuál es.

    Se busca entre las impresiones que existen de verdad, porque el modelo de
    visión puede errarle al set: primero por código, después por nombre del
    set y, si no, por número de coleccionista (cuando lo tiene una sola).
    """
    if not (set_codigo or set_nombre or numero):
        return None
    lista = impresiones(nombre)
    num = str(numero or "").split("/")[0].strip().lstrip("0").lower()
    con_numero = [i for i in lista if num and str(i["numero"] or "").lower() == num]

    codigo = str(set_codigo or "").strip().upper()
    del_set = [i for i in lista if codigo and i["set_codigo"] == codigo]
    if not del_set and set_nombre:
        del_set = [i for i in lista if _plano(i["set_nombre"]) == _plano(set_nombre)]
    if not del_set:
        return con_numero[0] if len(con_numero) == 1 else None

    # Un set puede traer la carta varias veces (normal, sin borde, showcase...):
    # manda el número; si no se leyó, la de número más bajo, que es la normal.
    exactas = [i for i in del_set if i in con_numero]
    solo_digitos = lambda i: int("".join(c for c in str(i["numero"]) if c.isdigit()) or 0)
    return (exactas or sorted(del_set, key=solo_digitos))[0]


def impresion_por_id(scryfall_id: str):
    datos = _pedir(f"https://api.scryfall.com/cards/{urllib.parse.quote(scryfall_id)}")
    return _impresion(datos) if datos else None


def impresion_por_set(nombre: str, set_codigo: str | None):
    """La impresión de una carta en un set dado (o la más reciente si no se sabe el set)."""
    if set_codigo:
        cod = urllib.parse.quote(f'!"{nombre}" set:{set_codigo.lower()}')
        datos = _pedir(f"https://api.scryfall.com/cards/search?q={cod}&unique=prints")
        if datos and datos.get("data"):
            return _impresion(datos["data"][0])
    datos = _pedir(f"https://api.scryfall.com/cards/named?exact={urllib.parse.quote(nombre)}")
    if not datos:
        datos = _pedir(f"https://api.scryfall.com/cards/named?fuzzy={urllib.parse.quote(nombre)}")
    return _impresion(datos) if datos else None


def total_pool_standard():
    """Cuántas cartas distintas son legales hoy en Standard. Se cachea un día."""
    if _pool_standard["total"] and time.time() - _pool_standard["cuando"] < 86400:
        return _pool_standard["total"]
    datos = _pedir("https://api.scryfall.com/cards/search?q=f%3Astandard&unique=cards")
    if datos and datos.get("total_cards"):
        _pool_standard.update(total=datos["total_cards"], cuando=time.time())
    return _pool_standard["total"]


# --- armado de mazos -------------------------------------------------------------

COLORES = {
    # Nombres en español
    "blanco": "W", "blanca": "W", "blancos": "W", "blancas": "W", "w": "W",
    "azul": "U", "azules": "U", "u": "U",
    "negro": "B", "negra": "B", "negros": "B", "negras": "B", "b": "B",
    "rojo": "R", "roja": "R", "rojos": "R", "rojas": "R", "r": "R",
    "verde": "G", "verdes": "G", "g": "G",
    "incoloro": "C", "incolora": "C", "incoloros": "C", "incoloras": "C", "c": "C",
    # Nombres en inglés
    "white": "W", "blue": "U", "black": "B", "red": "R", "green": "G", "colorless": "C",
    # Gremios (Guilds - 2 colores)
    "azorius": "WU", "dimir": "UB", "rakdos": "BR", "gruul": "RG", "selesnya": "GW",
    "orzhov": "WB", "izzet": "UR", "golgari": "BG", "boros": "WR", "simic": "UG",
    # Fragmentos y Clanes (Shards / Clans - 3 colores)
    "esper": "WUB", "grixis": "UBR", "jund": "BRG", "naya": "WRG", "bant": "GWU",
    "abzan": "WBG", "jeskai": "URW", "sultai": "UBG", "mardu": "WBR", "temur": "URG",
}
TIPOS = {
    "criatura": "creature", "criaturas": "creature",
    "instantaneo": "instant", "instantáneo": "instant", "instantaneos": "instant", "instantáneos": "instant",
    "conjuro": "sorcery", "conjuros": "sorcery",
    "encantamiento": "enchantment", "encantamientos": "enchantment",
    "artefacto": "artifact", "artefactos": "artifact",
    "tierra": "land", "tierras": "land",
    "planeswalker": "planeswalker", "planeswalkers": "planeswalker",
    "batalla": "battle",
}
FORMATOS = {"standard", "pioneer", "modern", "legacy", "vintage", "pauper", "commander", "historic", "brawl"}

_CODIGOS_COLOR_VALIDOS = {
    "W", "U", "B", "R", "G", "C",
    "WU", "UB", "BR", "RG", "GW", "WB", "UR", "BG", "WR", "UG",
    "WUB", "UBR", "BRG", "WRG", "GWU", "WBG", "URW", "UBG", "WBR", "URG",
    "WUBRG",
}


def _letras_de_color(colores: str) -> str:
    """'rojo y verde' / 'RG' / 'gruul' / 'rojo-verde' → 'RG'."""
    raw = (colores or "").replace("-", " ").replace("/", " ").replace(",", " ")
    texto = _plano(raw)
    texto = texto.replace("mono ", "")
    letras = []
    for palabra in texto.split():
        if palabra in COLORES:
            letras.extend(list(COLORES[palabra]))
        elif palabra.upper() in _CODIGOS_COLOR_VALIDOS:
            letras.extend(list(palabra.upper()))
        elif set(palabra) <= set("wubrgc") and len(palabra) <= 4 and all(c in "wubrgc" for c in palabra):
            letras.extend([c.upper() for c in palabra])
    return "".join(dict.fromkeys(letras))   # sin repetidos, en orden


def consulta_mazo(colores: str = "", formato: str = "", tipo: str = "", palabras_clave: str = "") -> str:
    """Arma la búsqueda de Scryfall para candidatas de un mazo."""
    partes = []
    letras = _letras_de_color(colores)
    if letras:
        partes.append(f"id<={letras}")
    fmt = _plano(formato or "standard").split(" ")[0] or "standard"
    partes.append(f"f:{fmt if fmt in FORMATOS else 'standard'}")
    t = TIPOS.get(_plano(tipo or ""), "")
    if t:
        partes.append(f"t:{t}")
    for palabra in (palabras_clave or "").replace(",", " ").split()[:3]:
        limpia = "".join(c for c in palabra if c.isalnum() or c == "-")
        if limpia:
            partes.append(f"(t:{limpia} or o:{limpia})")
    return " ".join(partes)


def candidatas_mazo(consulta: str) -> list:
    """Cartas de Scryfall para esa búsqueda, ordenadas por popularidad (EDHREC)."""
    datos = _pedir(
        f"https://api.scryfall.com/cards/search?q={urllib.parse.quote(consulta)}"
        "&unique=cards&order=edhrec"
    )
    resultado = []
    for c in (datos or {}).get("data", []):
        cara = c if c.get("type_line") else ((c.get("card_faces") or [{}])[0])
        resultado.append({
            "nombre": c.get("name"),
            "imagen": _imagen(c),
            "tipo": cara.get("type_line") or c.get("type_line") or "",
            "coste": cara.get("mana_cost") or c.get("mana_cost") or "",
            "colores": colores_de(c),
        })
    return resultado
