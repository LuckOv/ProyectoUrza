import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { QueryClientProvider } from "@tanstack/react-query";

import { consultas } from "../compartido/consultas.js";
import App from "./App.jsx";
import { ProveedorVerCarta } from "./VerCarta.jsx";
import "./styles.css";

createRoot(document.getElementById("root")).render(
  <StrictMode>
    <QueryClientProvider client={consultas}>
      <ProveedorVerCarta>
        <App />
      </ProveedorVerCarta>
    </QueryClientProvider>
  </StrictMode>
);
