/** Arithmetic helpers. */

export function add(a: number, b: number): number {
  return a + b;
}

export const square = (value: number): number => multiply(value, value);

function multiply(a: number, b: number): number {
  return a * b;
}

export class Calculator {
  total = 0;

  push(value: number): this {
    this.total = add(this.total, value);
    return this;
  }
}
