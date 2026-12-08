import { QueryClient } from "@tanstack/react-query";

/* Caché de lo que se le pide al backend (TanStack Query), compartida por toda
   la página. Al volver a una pantalla se ve al instante lo último que se trajo
   y, por atrás, se pide de nuevo: nunca queda un dato viejo en pantalla.
   retry: false → si el backend está apagado, el error sale enseguida. */
export const consultas = new QueryClient({
  defaultOptions: { queries: { retry: false } },
});

// Lo que viene de Scryfall (ediciones, nombres) casi no cambia.
export const DIEZ_MINUTOS = 10 * 60 * 1000;
