import { useEffect } from "react";

/* Deja scrollear la charla con la ruedita desde cualquier parte de la página
   (los costados, el título, la barra de escribir), no sólo encima de los mensajes. */
export function useRueditaEnTodaLaPagina(buscarZona) {
  useEffect(() => {
    let destino = null;      // a dónde va el scroll suave, para ir sumando vueltas de ruedita
    let olvidar;

    const girar = (e) => {
      if (e.ctrlKey || e.defaultPrevented || e.target.closest?.(".velo")) return;   // zoom, o un panel abierto
      const zona = buscarZona();
      if (!zona || zona.contains(e.target)) return;      // adentro ya scrollea solo
      const unidad = e.deltaMode === 1 ? 32 : e.deltaMode === 2 ? zona.clientHeight : 1;
      const cuanto = e.deltaY * unidad;
      const tope = zona.scrollHeight - zona.clientHeight;
      if (!cuanto || tope <= 0) return;
      if (Math.abs(cuanto) < 50) { destino = null; zona.scrollTop += cuanto; return; }   // touchpad
      destino = Math.min(tope, Math.max(0, (destino ?? zona.scrollTop) + cuanto));
      zona.scrollTo({ top: destino, behavior: "smooth" });
      clearTimeout(olvidar);
      olvidar = setTimeout(() => { destino = null; }, 350);
    };

    window.addEventListener("wheel", girar, { passive: true });
    return () => { window.removeEventListener("wheel", girar); clearTimeout(olvidar); };
  }, []);   // eslint-disable-line react-hooks/exhaustive-deps
}
