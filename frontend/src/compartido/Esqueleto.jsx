import { useState } from "react";

import "./esqueleto.css";

/* Imagen que muestra un "esqueleto" (la silueta con un brillo que pasa)
   mientras se descarga. El lugar lo reserva el CSS de cada pantalla con
   aspect-ratio, así la página no salta cuando la imagen aparece. */
export function Imagen({ src, className = "", alt = "", ...resto }) {
  const [lista, setLista] = useState(null);      // la última src que terminó (bien o mal)
  const terminar = () => setLista(src);
  return (
    <img
      {...resto}
      src={src}
      alt={alt}
      className={`${className}${lista === src ? "" : " esqueleto"}`.trim() || undefined}
      onLoad={terminar}
      onError={terminar}
    />
  );
}

/** Renglones de relleno para una lista de cartas que todavía no llegó. */
export function EsqueletoLista({ cantidad = 7 }) {
  return (
    <ul className="cajon-lista" aria-label="Cargando" aria-busy="true">
      {Array.from({ length: cantidad }, (_, i) => (
        <li key={i}>
          <div className="cajon-sinimagen esqueleto" />
          <div className="cajon-datos">
            <div className="esqueleto esqueleto-linea" style={{ width: `${70 - (i % 3) * 12}%` }} />
            <div className="esqueleto esqueleto-linea fina" style={{ width: "48%" }} />
          </div>
        </li>
      ))}
    </ul>
  );
}
