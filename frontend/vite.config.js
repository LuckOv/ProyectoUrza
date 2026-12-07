import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dos páginas: la tienda (index.html) y el panel del vendedor (vendedor.html).
// En desarrollo Vite sirve las dos solo; esto es para que `npm run build`
// también genere la del vendedor.
// El backend (uvicorn) corre en esta misma compu, en el puerto 8000.
const API_PROXY = {
  "/api": {
    target: "http://127.0.0.1:8000",
    changeOrigin: true,
    rewrite: (ruta) => ruta.replace(/^\/api/, ""),
  },
};

// Bloquea /api/admin a través del proxy para que Django Admin sólo sea accesible
// en localhost:8000/admin/ y nunca quede expuesto por un túnel público.
function bloquearAdminExterno() {
  const middleware = (req, res, next) => {
    if (req.url && /^\/api\/admin(\/|$|\?)/i.test(req.url)) {
      res.statusCode = 404;
      res.end("Not Found");
      return;
    }
    next();
  };
  return {
    name: "bloquear-admin-externo",
    configureServer(server) {
      server.middlewares.use(middleware);
    },
    configurePreviewServer(server) {
      server.middlewares.use(middleware);
    },
  };
}

const ALLOWED_HOSTS = [".ts.net", ".trycloudflare.com"];

export default defineConfig({
  plugins: [react(), bloquearAdminExterno()],
  // host: true → también se puede abrir desde otros dispositivos del mismo
  // wifi (Vite muestra la dirección "Network" al arrancar).
  // proxy: la página le pasa al backend todo lo que empieza con /api. Así el
  // navegador habla con UNA sola dirección (la de la página) y anda igual en
  // esta compu que desde otro dispositivo del wifi o un túnel HTTPS.
  server: { port: 5173, host: true, allowedHosts: ALLOWED_HOSTS, proxy: API_PROXY },
  preview: { port: 4173, host: true, allowedHosts: ALLOWED_HOSTS, proxy: API_PROXY },
  build: {
    rollupOptions: {
      input: {
        tienda: fileURLToPath(new URL("./index.html", import.meta.url)),
        vendedor: fileURLToPath(new URL("./vendedor.html", import.meta.url)),
      },
    },
  },
});
