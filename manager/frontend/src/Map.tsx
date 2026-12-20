import { useEffect, useState, type ReactNode } from "react";
const phone = matchMedia("(max-width: 760px)");
export function MapPanel({
  id,
  title,
  children,
  expanded = false,
}: {
  id?: string;
  title: string;
  children: ReactNode;
  expanded?: boolean;
}) {
  const [small, setSmall] = useState(phone.matches);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const update = () => setSmall(phone.matches);
    phone.addEventListener("change", update);
    return () => phone.removeEventListener("change", update);
  }, []);
  useEffect(() => {
    if (expanded) setOpen(true);
  }, [expanded]);
  return (
    <details
      id={id}
      className="collapsible-map"
      open={!small || open}
      onToggle={(e) => {
        if (small) setOpen(e.currentTarget.open);
      }}
    >
      <summary>{title}</summary>
      {children}
    </details>
  );
}
