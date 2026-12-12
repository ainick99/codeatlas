import { useState } from "react";
import { Button, Icon } from "./ui";

type Props = { label: string; onSave?: () => void };

export default function Toolbar({ label, onSave }: Props) {
  const [open, setOpen] = useState(false);
  const handleClick = () => {
    if (onSave) {
      onSave();
    }
    setOpen(!open);
  };
  return (
    <div className="toolbar">
      <Button onClick={handleClick}>{label}</Button>
      {open ? <Icon name="check" /> : null}
      <ui.Tooltip text={label} />
    </div>
  );
}

export const Divider = () => <hr />;
