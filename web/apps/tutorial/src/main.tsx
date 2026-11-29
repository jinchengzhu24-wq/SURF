import { render } from "preact";
import "@sokoban/ui-core/styles/tokens.css";
import "./styles/tutorial.css";
import { App } from "./App";

const root = document.getElementById("app");
if (root) {
  render(<App />, root);
}
