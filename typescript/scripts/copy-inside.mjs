// The in-sandbox helpers are uploaded into each sandbox as files, so they ship next to the compiled code.
import { cpSync, mkdirSync } from "node:fs";
mkdirSync("dist/inside", { recursive: true });
cpSync("src/inside", "dist/inside", { recursive: true });
