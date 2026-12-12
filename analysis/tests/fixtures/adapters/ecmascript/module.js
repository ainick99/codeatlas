/**
 * Every import and export form the adapter reports.
 * @module module
 */

import React, { useState as useLocalState, useEffect } from "react";
import * as path from "node:path";
import "./polyfills.js";
import config from './config.json';

const fs = require("fs");
const { readFile, writeFile } = require('fs/promises');
const plugin = require(pluginName);
const lazy = import("./lazy.js");
const templated = import(`./templated.js`);
const computed = import(`./locales/${lang}.js`);

export * from "./reexported.js";
export * as utils from "./utils/index.js";
export { format, parse as parseDate } from "./dates.js";

let counter = 0;
var legacy = true;

/** Adds two numbers. */
export function add(a, b) {
  return a + b;
}

export const multiply = (a, b) => a * b;

function* ids() {
  yield counter++;
}

class Store extends EventEmitter {
  #items = [];
  static instances = 0;
  onChange = () => this.emit("change");

  get size() {
    return this.#items.length;
  }

  add(item) {
    this.#items.push(item);
    this.onChange();
    return new Entry(item);
  }
}

export { Store, legacy as old };
export default counter;

module.exports = { add };
