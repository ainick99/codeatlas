import { square } from "../utils/math";

type ButtonProps = { size: number; label: string };

export function Button({ size, label }: ButtonProps) {
  return <button style={{ width: square(size) }}>{label}</button>;
}

export function IconButton(props: ButtonProps) {
  return <Button {...props} />;
}
