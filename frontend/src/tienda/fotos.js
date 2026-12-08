import { useEffect, useRef, useState } from "react";

/* Todo lo de adjuntar fotos para Karn: achicarlas, pegarlas con Ctrl+V y
   arrastrarlas a cualquier parte de la página. */

// Una foto de celular pesa varios MB: se achica acá antes de mandarla. Con
// 1600 px de lado Karn lee bien la carta y el envío es mucho más rápido.
const LADO_MAXIMO_FOTO = 1600;

export async function achicarFoto(archivo) {
  const url = URL.createObjectURL(archivo);
  try {
    const img = new Image();
    img.src = url;
    await img.decode();
    const escala = Math.min(1, LADO_MAXIMO_FOTO / Math.max(img.naturalWidth, img.naturalHeight));
    const lienzo = document.createElement("canvas");
    lienzo.width = Math.round(img.naturalWidth * escala);
    lienzo.height = Math.round(img.naturalHeight * escala);
    const ctx = lienzo.getContext("2d");
    ctx.fillStyle = "#fff";   // los PNG transparentes pasan a JPG con fondo blanco
    ctx.fillRect(0, 0, lienzo.width, lienzo.height);
    ctx.drawImage(img, 0, 0, lienzo.width, lienzo.height);
    return lienzo.toDataURL("image/jpeg", 0.85);
  } finally {
    URL.revokeObjectURL(url);
  }
}

const traeArchivos = (e) => [...(e.dataTransfer?.types || [])].includes("Files");

/** Escucha Ctrl+V y arrastrar en toda la página. `onArchivo(archivo)` recibe lo
 *  que se soltó o pegó. Devuelve si hay algo arrastrándose encima, para el cartel. */
export function useSoltarYPegar(onArchivo) {
  const [arrastrando, setArrastrando] = useState(false);
  const avisar = useRef(onArchivo);
  avisar.current = onArchivo;

  useEffect(() => {
    // Arrastrar una imagen de la propia página (ej. del catálogo) no cuenta.
    let propia = false;
    const empezar = () => { propia = true; };
    const terminar = () => { propia = false; setArrastrando(false); };

    const encima = (e) => {
      if (propia || !traeArchivos(e)) return;
      e.preventDefault();               // sin esto el navegador abre la foto y se pierde la charla
      e.dataTransfer.dropEffect = "copy";
      setArrastrando(true);
    };
    const salir = (e) => { if (!e.relatedTarget) setArrastrando(false); };   // salió de la ventana
    const soltar = (e) => {
      if (propia || !traeArchivos(e)) return;
      e.preventDefault();
      setArrastrando(false);
      const archivos = [...e.dataTransfer.files];
      const elegido = archivos.find((a) => a.type.startsWith("image/")) || archivos[0];
      if (elegido) avisar.current(elegido);
    };
    const pegar = (e) => {
      // Si además trae texto (ej. copiado de Word), se deja pegar el texto.
      if (e.clipboardData?.types.includes("text/plain")) return;
      const foto = [...(e.clipboardData?.files || [])].find((a) => a.type.startsWith("image/"));
      if (!foto) return;
      e.preventDefault();
      avisar.current(foto);
    };

    const eventos = [["dragstart", empezar], ["dragend", terminar], ["dragenter", encima], ["dragover", encima],
                     ["dragleave", salir], ["drop", soltar], ["paste", pegar]];
    eventos.forEach(([n, f]) => window.addEventListener(n, f));
    return () => eventos.forEach(([n, f]) => window.removeEventListener(n, f));
  }, []);

  return arrastrando;
}
