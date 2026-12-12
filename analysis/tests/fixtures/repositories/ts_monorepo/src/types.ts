export interface Shape {
  sides: number;
}

export interface Polygon extends Shape {
  name: string;
}

export type Sides = Shape["sides"];
