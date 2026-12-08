"""Lo que sólo existe en la API de Django: fotos para Karn, bot de Telegram y /admin/.

Gemini no se llama nunca: se reemplazan las respuestas de Karn.
"""
import base64

import pytest
from conftest import CLAVE, alta, id_de

from agentes import karn
from tienda import admin_reportes, base, cartas, inventario, telegram_notif


@pytest.fixture
def telegram(monkeypatch):
    """Bot con la red simulada. Devuelve (comando, textos enviados)."""
    from tienda.management.commands.run_telegram_bot import Command
    enviados = []
    monkeypatch.setattr(telegram_notif, "enviar_mensaje", lambda chat, texto, **k: enviados.append(texto) or True)
    monkeypatch.setattr(telegram_notif, "descargar_foto", lambda f: (b"foto", "image/png"))
    cmd = Command()
    monkeypatch.setattr(cmd, "enviar_accion", lambda *a: None)
    return cmd, enviados


def _karn_ve(monkeypatch, nombre):
    def identificar(img, mime="image/jpeg"):
        variantes = inventario.variantes_de(nombre)
        total = sum(v["cantidad"] for v in variantes)
        return {"exito": True, "nombre": nombre, "set_codigo": None, "edicion": None, "stock_edicion": 0, "grado": "Sin graduar", "detalles": "",
                "en_stock": total > 0, "unidades_stock": total, "variantes": variantes, "carta": cartas.buscar(nombre)}
    monkeypatch.setattr(karn, "identificar_carta", identificar)


def _foto(mb):
    return "data:image/jpeg;base64," + base64.b64encode(b"x" * int(mb * 1024 * 1024)).decode()


def _precio_vacio(item_id):
    with base.conectar() as con:
        con.execute("UPDATE inventario SET precio_usd = NULL WHERE id = ?", (item_id,))


# --- fotos en el chat -------------------------------------------------------------

def test_foto_de_celular_entra(web, monkeypatch):
    alta(web, "Get Lost", cantidad=2, precio=3)
    _karn_ve(monkeypatch, "Get Lost")
    r = web.post("/chat", json={"thread_id": "f", "texto": "", "imagen_base64": _foto(6)})
    assert r.status_code == 200 and r.json()["agentes"] == ["Karn", "Tibalt"], r.text[:300]
    assert "desde ARS$ 3.000" in r.json()["texto"]


def test_foto_exagerada_avisa(web):
    r = web.post("/chat", json={"thread_id": "f", "texto": "", "imagen_base64": _foto(13)})
    assert r.status_code == 413 and "pesada" in r.json()["detail"]


def test_foto_de_carta_sin_precio(web, monkeypatch):
    _precio_vacio(alta(web, "Get Lost", cantidad=2, precio=3)["id"])
    _karn_ve(monkeypatch, "Get Lost")
    texto = web.post("/chat", json={"thread_id": "f", "texto": "", "imagen_base64": _foto(0.01)}).json()["texto"]
    assert "None" not in texto and "se confirma en el local" in texto


def test_despues_de_la_foto_urza_sabe_de_que_carta_se_habla(web, monkeypatch, guion, llamadas):
    alta(web, "Get Lost", cantidad=2, precio=3)
    _karn_ve(monkeypatch, "Get Lost")
    web.post("/chat", json={"thread_id": "memo", "texto": "", "imagen_base64": _foto(0.01)})
    guion += [{"name": "agregar_al_carrito", "args": {"nombre_carta": "Get Lost", "cantidad": 1}}, "Listo, la sumé."]
    r = web.post("/chat", json={"thread_id": "memo", "texto": "sí, sumala"}).json()
    assert r["error"] == "" and [i["nombre"] for i in r["carrito"]] == ["Get Lost"]
    historial = [(m.type, str(m.content)) for m in llamadas[0]]
    assert [t for t, _ in historial] == ["system", "human", "ai", "human"]
    assert "foto" in historial[1][1] and "Get Lost" in historial[2][1]


def test_foto_a_mitad_de_una_charla(web, monkeypatch, guion, llamadas):
    alta(web, "Get Lost", cantidad=2, precio=3)
    _karn_ve(monkeypatch, "Get Lost")
    guion += ["Hola.", "Dale."]
    web.post("/chat", json={"thread_id": "mitad", "texto": "hola"})
    web.post("/chat", json={"thread_id": "mitad", "texto": "", "imagen_base64": _foto(0.01)})
    assert web.post("/chat", json={"thread_id": "mitad", "texto": "ok"}).json()["texto"] == "Dale."
    assert [m.type for m in llamadas[-1]] == ["system", "human", "ai", "human", "ai", "human"]


def _gemini_dice(monkeypatch, respuesta):
    class Gemini:
        class models:
            @staticmethod
            def generate_content(model, contents):
                if isinstance(respuesta, Exception):
                    raise respuesta
                return type("R", (), {"text": respuesta})()
    monkeypatch.setattr(karn, "_obtener_cliente", lambda: Gemini)
    monkeypatch.setattr(karn, "_preparar_imagen_bytes", lambda img, mime: img)
    monkeypatch.setattr(karn, "ESPERA_REINTENTO", 0)


@pytest.mark.parametrize("respuesta", ['{"es_carta": false}', '```json\n{"nombre_ingles": null, "nombre_es": null}\n```'])
def test_foto_que_no_es_una_carta(web, monkeypatch, respuesta):
    _gemini_dice(monkeypatch, respuesta)
    r = web.post("/chat", json={"thread_id": "f", "texto": "", "imagen_base64": _foto(0.01)}).json()
    assert r["error"] == karn.NO_ES_CARTA and r["carta"] is None


def test_foto_de_carta_con_la_respuesta_de_gemini(web, monkeypatch):
    alta(web, "Get Lost", cantidad=2, precio=3)
    _gemini_dice(monkeypatch, '```json\n{"es_carta": true, "nombre_ingles": "Get Lost", "grado": "Sin graduar"}\n```')
    r = web.post("/chat", json={"thread_id": "f", "texto": "", "imagen_base64": _foto(0.01)}).json()
    assert not r.get("error") and r["carta"]["nombre"] == "Get Lost" and "2 unidades" in r["texto"]


def _mandar_foto(web, monkeypatch, **datos):
    import json
    _gemini_dice(monkeypatch, json.dumps({"es_carta": True, "nombre_ingles": "Blind Seer", **datos}))
    r = web.post("/chat", json={"thread_id": "ed", "texto": "", "imagen_base64": _foto(0.01)}).json()
    assert not r.get("error"), r
    return r["carta"], r["texto"]


@pytest.mark.parametrize("leido", [{"set_codigo": "pls"}, {"set_codigo": "xxx", "set_nombre": "Planeshift"},
                                   {"set_codigo": None, "numero": "101/143"}])
def test_foto_muestra_la_edicion_de_la_foto(web, monkeypatch, leido):
    """Scryfall devuelve Invasion por defecto; la foto era de Planeshift."""
    carta, texto = _mandar_foto(web, monkeypatch, **leido)
    assert carta["edicion"] == "Planeshift" and id_de("Blind Seer", 1) in carta["imagen"]
    assert float(carta["precio_mercado_usd"]) == 3.2 and carta["variantes"] == []
    assert "(Planeshift, Sin graduar)" in texto and "no la tenemos" in texto


def test_foto_sin_edicion_avisa_que_la_imagen_es_de_referencia(web, monkeypatch):
    carta, texto = _mandar_foto(web, monkeypatch, set_codigo="zzz")
    assert carta["edicion"] == "Invasion" and "edición sin identificar" in texto and "de referencia" in texto


def test_foto_de_una_edicion_y_la_tienda_tiene_otra(web, monkeypatch):
    alta(web, "Blind Seer", 0, cantidad=1, precio=4)
    carta, texto = _mandar_foto(web, monkeypatch, set_codigo="pls")
    assert "De esa edición no tenemos, pero sí hay 1 unidad de otra: Invasion (desde ARS$ 4.000)" in texto
    assert [v["set_nombre"] for v in carta["variantes"]] == ["Invasion"]
    alta(web, "Blind Seer", 1, cantidad=2, precio=3)
    carta, texto = _mandar_foto(web, monkeypatch, set_codigo="pls")
    assert "Tenemos 3 unidades" in texto and "De esa misma edición: 2." in texto
    assert [v["set_nombre"] for v in carta["variantes"]] == ["Planeshift", "Invasion"]


def test_foto_agotada_en_otra_edicion_muestra_la_de_la_foto(web, monkeypatch):
    item = alta(web, "Blind Seer", 0, cantidad=1, precio=4)
    web.patch(f"/vendedor/inventario/{item['id']}", headers=CLAVE, json={"cantidad": 0})
    carta, _ = _mandar_foto(web, monkeypatch, set_codigo="pls")
    assert carta["edicion"] == "Planeshift" and carta["variantes"] == []


@pytest.mark.parametrize("codigo, dice", [(404, "GEMINI_MODELO"), (429, "cupo"), (503, "saturado")])
def test_errores_de_gemini_se_entienden(web, monkeypatch, codigo, dice):
    from google.genai import errors
    _gemini_dice(monkeypatch, errors.APIError(codigo, {"error": {"code": codigo, "message": "x", "status": "Y"}}))
    r = web.post("/chat", json={"thread_id": "f", "texto": "", "imagen_base64": _foto(0.01)}).json()
    assert dice in r["error"] and "{" not in r["error"]


@pytest.mark.parametrize("fallas, usados", [
    ([503], [0, 0]),                  # se recupera en el reintento
    ([503, 503], [0, 0, 1]),          # sigue saturado: otro modelo
    ([429, 404], [0, 1, 2]),          # sin cupo y retirado: sin reintentar
    ([400], [0]),                     # clave o pedido inválido: no insiste
])
def test_gemini_reintenta_y_cambia_de_modelo(monkeypatch, fallas, usados):
    from google.genai import errors
    monkeypatch.setattr(karn, "ESPERA_REINTENTO", 0)
    pendientes, modelos = list(fallas), []

    class Gemini:
        class models:
            @staticmethod
            def generate_content(model, contents):
                modelos.append(model)
                if pendientes:
                    raise errors.APIError(pendientes.pop(0), {"error": {"message": "x", "status": "Y"}})
                return "ok"

    if fallas == [400]:
        with pytest.raises(errors.APIError):
            karn.generar(Gemini, ["foto"])
    else:
        assert karn.generar(Gemini, ["foto"]) == "ok"
    assert modelos == [karn.MODELOS[i] for i in usados]


def test_foto_de_mesa_sin_palabras_clave_auto_detecta_y_consulta_ajani(web, monkeypatch):
    """Si el jugador manda una foto de mesa sin decir 'mesa'/'jugada', Karn la detecta
    visualmente (es_mesa: true), trae los textos oficiales de Scryfall y consulta a Ajani."""
    respuestas = [
        '{"es_mesa": true}',
        "- Jugador A: Get Lost en pila apuntando a Blind Seer.\nCARTAS_DETECTADAS: Get Lost | Blind Seer",
    ]
    preguntas_ajani = []

    class Gemini:
        class models:
            @staticmethod
            def generate_content(model, contents):
                return type("R", (), {"text": respuestas.pop(0)})()

    class Juez:
        @staticmethod
        def invoke(pregunta):
            preguntas_ajani.append(pregunta)
            return "La jugada es válida según la regla 601.2."

    monkeypatch.setattr(karn, "_obtener_cliente", lambda: Gemini)
    monkeypatch.setattr(karn, "_preparar_imagen_bytes", lambda img, mime: img)
    monkeypatch.setattr("agentes.reglas.consultar_reglas_mtg", Juez)

    r = web.post("/chat", json={"thread_id": "mesa_auto", "texto": "¿qué pasa acá?", "imagen_base64": _foto(0.01)}).json()
    assert not r.get("error")
    assert r["agentes"] == ["Karn", "Ajani"]
    assert "601.2" in r["texto"] and "CARTAS_DETECTADAS" not in r["texto"]
    assert len(preguntas_ajani) == 1
    assert "Get Lost" in preguntas_ajani[0] and "Texto oficial (Scryfall)" in preguntas_ajani[0]


def test_es_consulta_de_mesa_frases_naturales():
    assert karn.es_consulta_de_mesa("interpreta esta jugada")
    assert karn.es_consulta_de_mesa("¿quién gana el combate?")
    assert karn.es_consulta_de_mesa("¿cómo se resuelve esto?")
    assert not karn.es_consulta_de_mesa("¿tenés esta carta en stock?")
    assert not karn.es_consulta_de_mesa("¿puedo comprar esta carta?")
    assert not karn.es_consulta_de_mesa("¿tienen esta carta en stock para mi partida?")
    assert not karn.es_consulta_de_mesa("")
    assert karn.es_consulta_de_tienda("¿tienen esta carta en stock?")
    assert karn.es_consulta_de_tienda("¿cuánto sale?")
    assert not karn.es_consulta_de_tienda("¿es válida esta jugada?")


def test_foto_consulta_de_stock_nunca_deriva_a_ajani(web, monkeypatch):
    """Si el jugador pregunta explícitamente por stock/precio, jamás debe mandar a Ajani."""
    alta(web, "Get Lost", cantidad=2, precio=3)
    prompts = []

    class Gemini:
        class models:
            @staticmethod
            def generate_content(model, contents):
                prompts.append(contents[1])
                return type("R", (), {"text": '{"es_carta": true, "nombre_ingles": "Get Lost", "grado": "Sin graduar"}'})()

    monkeypatch.setattr(karn, "_obtener_cliente", lambda: Gemini)
    monkeypatch.setattr(karn, "_preparar_imagen_bytes", lambda img, mime: img)

    r = web.post("/chat", json={"thread_id": "stk", "texto": "¿tienen esta carta en stock?", "imagen_base64": _foto(0.01)}).json()
    assert not r.get("error")
    assert r["agentes"] == ["Karn", "Tibalt"]
    assert "Get Lost" in r["texto"] and "2 unidades" in r["texto"]
    assert "es_mesa" not in prompts[0] or "PARTIDA EN CURSO" not in prompts[0]


def test_geometria_box_2d_detecta_giradas_y_enderezadas():
    # Imagen 1024x575 (como una foto horizontal de celular)
    # Tierra acostada (271x194 px -> ratio 1.40) => GIRADA
    assert karn._estado_por_box([599, 517, 936, 782], 1024, 575) == "GIRADA (tapped)"
    # Carta vertical (180x255 px -> ratio 0.71) => ENDEREZADA
    assert karn._estado_por_box([100, 200, 543, 376], 1024, 575) == "ENDEREZADA (untapped)"
    # Carta en diagonal (~317x289 px -> ratio 1.10) => INCLINADA
    assert karn._estado_por_box([43, 332, 545, 642], 1024, 575) == "INCLINADA / DIAGONAL"


def test_tool_use_failed_reintenta_y_no_muestra_json_crudo(web, guion):
    err = Exception("Error code: 400 - {'error': {'code': 'tool_use_failed', 'message': \"attempted to call tool 'sugerirCartasMazo'\"}}")
    # Caso 1: falla una vez con camelCase y se recupera en el reintento transparente
    guion += [err, "Para tu mazo te recomiendo Llanowar Elves."]
    r1 = web.post("/chat", json={"thread_id": "retry_ok", "texto": "recomendaciones para mi deck"}).json()
    assert not r1.get("error") and "Llanowar Elves" in r1["texto"]

    # Caso 2: falla dos veces seguidas -> mensaje amigable sin JSON ni XML crudo
    guion += [err, err]
    r2 = web.post("/chat", json={"thread_id": "retry_fail", "texto": "recomendaciones para mi deck"}).json()
    assert r2.get("error") and "{" not in r2["error"] and "tool_use_failed" not in r2["error"]


# --- Telegram ---------------------------------------------------------------------

def test_telegram_foto_de_mesa(web, telegram, monkeypatch):
    """Se simula sólo Gemini y el juez: la firma de karn.analizar_mesa_y_jugada es la de verdad."""
    cmd, enviados = telegram
    pedidos = []

    class Gemini:
        class models:
            @staticmethod
            def generate_content(model, contents):
                pedidos.append(contents)
                return type("R", (), {"text": "Dos elfos enderezados."})()

    class Juez:
        @staticmethod
        def invoke(pregunta):
            return "Es legal según la regla 508.1."

    monkeypatch.setattr(karn, "_obtener_cliente", lambda: Gemini)
    monkeypatch.setattr(karn, "_preparar_imagen_bytes", lambda img, mime: (img, mime))
    monkeypatch.setattr("agentes.reglas.consultar_reglas_mtg", Juez)
    cmd.procesar_foto(1, [{"file_id": "a"}], "¿es válida esta jugada?", "Cori")
    assert "Dos elfos enderezados." in enviados[-1] and "508.1" in enviados[-1]
    assert pedidos[0][0] == (b"foto", "image/png") and "¿es válida esta jugada?" in pedidos[0][1]


def test_telegram_foto_de_carta_y_despues_texto(web, telegram, monkeypatch, guion, llamadas):
    cmd, enviados = telegram
    _precio_vacio(alta(web, "Get Lost", cantidad=2, precio=3)["id"])
    _karn_ve(monkeypatch, "Get Lost")
    cmd.procesar_foto(77, [{"file_id": "a"}], "", "Cori")
    assert "Get Lost" in enviados[-1] and "se confirma en el local" in enviados[-1]
    guion.append("Dale.")
    cmd.procesar_update({"update_id": 1, "message": {"chat": {"id": 77, "type": "private"},
                                                     "from": {"id": 5, "first_name": "Cori"},
                                                     "text": "sí, reservame una"}}, "UrzaBot", "")
    assert enviados[-1] == "Dale." and any("Get Lost" in str(m.content) for m in llamadas[0] if m.type == "ai")


def test_telegram_mensaje_largo_va_en_partes(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:test")
    textos = []
    monkeypatch.setattr(telegram_notif.requests, "post",
                        lambda url, json, timeout: textos.append(json["text"]) or type("R", (), {"ok": True})())
    largo = "\n".join(f"renglón {i}" for i in range(900))
    assert telegram_notif.enviar_mensaje(1, largo)
    assert len(textos) > 1 and max(map(len, textos)) <= 4096 and "\n".join(textos) == largo


# --- reportes y mazos ---------------------------------------------------------------

def test_ventas_no_suma_rechazados_y_alertas_muestra_agotadas(web):
    a = alta(web, "Get Lost", cantidad=1, precio=3)
    fecha = base.ahora().date().isoformat()
    p = web.post("/vendedor/pedidos", headers=CLAVE, json={
        "nombre": "A", "apellido": "B", "fecha_retiro": fecha, "hora_retiro": "12:00",
        "items": [{"inventario_id": a["id"], "cantidad": 1}]}).json()
    assert "*Hoy:* 1 pedidos — *ARS$ 3.000*" in admin_reportes.resumen_ventas()
    assert "Agotadas (1 cartas)" in admin_reportes.resumen_alertas()
    web.patch(f"/vendedor/pedidos/{p['id']}", headers=CLAVE, json={"estado": "rechazada"})
    assert "*Hoy:* 0 pedidos — *ARS$ 0*" in admin_reportes.resumen_ventas()
    assert "Agotadas" not in admin_reportes.resumen_alertas()


def test_saheeli_con_una_carta_sin_precio(web):
    from agentes import saheeli
    _precio_vacio(alta(web, "Get Lost", cantidad=2, precio=3)["id"])
    texto, abanico = saheeli.asesorar_mazo("mazo blanco", colores="blanco")
    assert "sin precio (se confirma en el local)" in texto and any(c["nombre"] == "Get Lost" for c in abanico)


# --- Django Admin ---------------------------------------------------------------------

def test_admin_anda_despues_de_migrate(web):
    """Los dos comandos que pide COMANDOS.md: crean sólo las tablas de Django y no tocan las de la tienda."""
    from django.contrib.auth import get_user_model
    from django.core.management import call_command
    from django.db import connection
    from django.test import Client
    alta(web, "Get Lost", cantidad=2, precio=3)
    connection.close()
    try:
        call_command("migrate", verbosity=0)
        get_user_model().objects.create_superuser("admin", "a@a.com", "clave-de-prueba")
        c = Client()
        assert c.login(username="admin", password="clave-de-prueba")
        for modelo in ("inventario", "pedido", "propuesta", "carrito", "movimiento", "descuento", "configuracion"):
            assert c.get(f"/admin/tienda/{modelo}/").status_code == 200, modelo
        assert b"Get Lost" in c.get("/admin/tienda/inventario/").content
    finally:
        connection.close()
    assert [i["nombre"] for i in inventario.listar()] == ["Get Lost"]
