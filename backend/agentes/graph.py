from typing import Annotated
from typing_extensions import TypedDict
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph import StateGraph, START
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode, tools_condition
from agentes.agent_sales import agente_ventas  # Importamos la nueva función/wrapper
from agentes.tools import lista_tools

# 1. Definimos el Estado (la memoria del grafo)
class State(TypedDict):
    messages: Annotated[list, add_messages]

# 2. Inicializamos el grafo
grafo_urza = StateGraph(State)

# 3. Nodo principal: Acá va el nuevo código que inyecta el System Prompt
def nodo_ventas(state: State):
    respuesta = agente_ventas(state["messages"])
    return {"messages": [respuesta]}

# 4. Nodo secundario: Ejecución de las herramientas
#
# Si una herramienta revienta (Scryfall caído, la base ocupada...), el error
# vuelve al modelo como respuesta de la herramienta en vez de cortar el grafo.
# Si cortara, el historial quedaba con un pedido de herramienta sin respuesta
# y Groq rechazaba TODOS los mensajes siguientes de esa charla (error 400).
def _error_de_herramienta(e: Exception) -> str:
    if type(e).__name__ == "ToolInvocationError":
        # Argumentos mal armados por el modelo: se le devuelve el detalle para que corrija.
        return getattr(e, "message", str(e))
    print(f"[tools] {type(e).__name__}: {e}")
    return (f"La herramienta falló ({type(e).__name__}). Decile al jugador que no pudiste "
            "consultarlo ahora y que pruebe de nuevo en un rato. No inventes el dato.")


nodo_tools = ToolNode(tools=lista_tools, handle_tool_errors=_error_de_herramienta)

# 5. Agregamos los nodos al grafo
grafo_urza.add_node("Ventas", nodo_ventas)
grafo_urza.add_node("tools", nodo_tools)

# 6. Definimos las rutas (Edges)
grafo_urza.add_edge(START, "Ventas")
grafo_urza.add_conditional_edges("Ventas", tools_condition)
grafo_urza.add_edge("tools", "Ventas")

# 7. Compilamos el grafo con memoria a corto plazo
from langgraph.checkpoint.memory import MemorySaver
memoria = MemorySaver()
app_graph = grafo_urza.compile(checkpointer=memoria)


# Tope de lo que se guarda de un turno con foto: el análisis de una mesa es
# largo y se volvería a mandar a Groq en cada mensaje siguiente.
MAX_TURNO_FOTO = 1500


def recordar_turno(thread_id: str, jugador: str, urza: str) -> None:
    """Suma a la memoria de la charla un turno que no pasó por el grafo (las
    fotos las contesta Karn directo). Lo usan la web y el bot de Telegram."""
    if len(urza) > MAX_TURNO_FOTO:
        urza = urza[:MAX_TURNO_FOTO] + "…"
    app_graph.update_state(
        {"configurable": {"thread_id": thread_id}},
        {"messages": [HumanMessage(content=jugador), AIMessage(content=urza)]},
        as_node="Ventas",
    )
