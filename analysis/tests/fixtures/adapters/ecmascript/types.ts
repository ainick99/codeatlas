import type { Config } from "./config";
import { type Theme, palette } from "./theme";
import fs = require("fs");
export type { Options } from "./options";

/** A shape with sides. */
export interface Shape extends Named, Sized<number> {
  sides: number;
  area(): number;
}

export type Pair<T> = [T, T];

export enum Color {
  Red,
  Green = "green",
}

export namespace Geometry {
  export function perimeter(shape: Shape): number {
    return shape.sides;
  }
  const hidden = 1;
}

declare module "legacy-lib" {
  export function legacy(): void;
}

declare function external(value: string): void;

export abstract class Base<T> extends Model implements Shape, Serializable<T> {
  abstract area(): number;
  private readonly sides: number = 3;
  name: string;

  convert(value: string): T;
  convert(value: number): T;
  convert(value: string | number): T {
    return value as T;
  }

  @memoize()
  describe(): string {
    return `${this.name}: ${this.sides}`;
  }
}
