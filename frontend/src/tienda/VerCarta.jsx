import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";

/* Ventana con la carta en grande, para poder leerla. Se abre con un clic en
   cualquier carta de la tienda (chat, abanico, catálogo y carrito) y se cierra
   con la ×, con Esc o haciendo clic afuera.

     const verCarta = useVerCarta();
     verCarta([{ nombre, imagen, detalle }], indice)

   Si vienen varias (el abanico), se pasan con las flechas. */

const Contexto = createContext(() => {});
export const useVerCarta = () => useContext(Contexto);

/** Props para que un elemento abra la carta con clic, Enter o espacio. */
export function abreCon(accion, nombre) {
  return {
    role: "button",
    tabIndex: 0,
    title: "Ver en grande",
    "aria-label": `Ver ${nombre} en grande`,
    onClick: accion,
    onKeyDown: (e) => {
      if (e.key !== "Enter" && e.key !== " ") return;
      e.preventDefault();
      accion();
    },
  };
}

/** La misma imagen de Scryfall, en el tamaño grande (672 × 936). */
export function enGrande(url) {
  return url?.replace(/^(https:\/\/cards\.scryfall\.io\/)(small|normal)\//, "$1large/");
}

function Ventana({ cartas, inicial, onCerrar }) {
  const [i, setI] = useState(inicial);
  const [grande, setGrande] = useState(null);      // la última que terminó de bajar
  const cerrarRef = useRef(null);
  const carta = cartas[i];
  const varias = cartas.length > 1;
  const mover = (paso) => setI((n) => (n + paso + cartas.length) % cartas.length);

  // Mientras baja la grande se ve la que ya estaba en pantalla, así no hay espera.
  useEffect(() => {
    const url = enGrande(carta.imagen);
    if (!url || url === carta.imagen) return;
    const img = new Image();
    img.onload = () => setGrande(url);
    img.src = url;
    return () => { img.onload = null; };
  }, [carta.imagen]);

  // El foco va a la × y, al cerrar, vuelve a la carta que se había tocado.
  useEffect(() => {
    const antes = document.activeElement;
    cerrarRef.current?.focus();
    return () => antes?.focus?.({ preventScroll: true });
  }, []);

  // En captura: así Esc cierra sólo esta ventana y no el catálogo de atrás.
  useEffect(() => {
    const tecla = (e) => {
      if (e.key === "Escape") onCerrar();
      else if (varias && e.key === "ArrowLeft") mover(-1);
      else if (varias && e.key === "ArrowRight") mover(1);
      else return;
      e.stopPropagation();
      e.preventDefault();
    };
    window.addEventListener("keydown", tecla, true);
    return () => window.removeEventListener("keydown", tecla, true);
  });

  const url = enGrande(carta.imagen);
  return (
    <div className="velo ver-carta" role="dialog" aria-modal="true" aria-label={carta.nombre} onClick={onCerrar}>
      <button ref={cerrarRef} className="ver-carta-cerrar" onClick={onCerrar} aria-label="Cerrar">×</button>
      {varias && (
        <button className="ver-carta-flecha izq" onClick={(e) => { e.stopPropagation(); mover(-1); }} aria-label="Carta anterior">‹</button>
      )}
      <figure onClick={(e) => e.stopPropagation()}>
        <img src={grande === url ? url : carta.imagen} alt={carta.nombre} draggable="false" />
        <figcaption>
          <strong>{carta.nombre}</strong>
          {carta.detalle && <span>{carta.detalle}</span>}
          {varias && <span>{i + 1} de {cartas.length}</span>}
        </figcaption>
      </figure>
      {varias && (
        <button className="ver-carta-flecha der" onClick={(e) => { e.stopPropagation(); mover(1); }} aria-label="Carta siguiente">›</button>
      )}
    </div>
  );
}

export function ProveedorVerCarta({ children }) {
  const [abierta, setAbierta] = useState(null);
  const cerrar = useCallback(() => setAbierta(null), []);
  const ver = useCallback((cartas, indice = 0) => {
    const elegida = cartas[indice];
    const conImagen = cartas.filter((c) => c.imagen);
    if (elegida?.imagen) setAbierta({ cartas: conImagen, inicial: conImagen.indexOf(elegida) });
  }, []);
  return (
    <Contexto.Provider value={ver}>
      {children}
      {abierta && <Ventana {...abierta} onCerrar={cerrar} />}
    </Contexto.Provider>
  );
}
