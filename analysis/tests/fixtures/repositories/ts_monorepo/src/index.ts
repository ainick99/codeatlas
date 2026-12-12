import { readFileSync } from "node:fs";
import path from "path";
import React from "react";
import { add, Calculator } from "./utils/math.js";
import type { Shape } from "./types";
import { Button } from "@app/components";
import { theme } from "@acme/ui";
import "./polyfills";

export * from "./types";

export async function main(file: string): Promise<number> {
  const calculator = new Calculator();
  const text = readFileSync(path.join(file), "utf8");
  const plugin = await import(text);
  console.log(React, Button, theme, plugin);
  return add(calculator.total, text.length);
}
