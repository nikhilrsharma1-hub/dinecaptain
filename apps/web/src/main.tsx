import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./styles/index.css";

const root = createRoot(document.getElementById("root")!);

// `--mode prototype` builds the standalone design prototype (one shareable HTML file).
if (import.meta.env.MODE === "prototype") {
  import("./proto/Shell").then(({ Shell }) => root.render(<StrictMode><Shell /></StrictMode>));
} else {
  import("./app/App").then(({ App }) => root.render(<StrictMode><App /></StrictMode>));
}
