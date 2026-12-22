import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
// Bundled fonts (no external request — keeps the "nothing leaves your browser" promise).
import "@fontsource/press-start-2p";
import "@fontsource/vt323";
import "@fontsource/nunito/700.css";
import "@fontsource/nunito/800.css";
import "./styles.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
