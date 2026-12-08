import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { QueryClientProvider } from "@tanstack/react-query";

import { consultas } from "../compartido/consultas.js";
import Panel from "./Panel.jsx";
import "./vendedor.css";

createRoot(document.getElementById("root")).render(
  <StrictMode>
    <QueryClientProvider client={consultas}>
      <Panel />
    </QueryClientProvider>
  </StrictMode>
);
