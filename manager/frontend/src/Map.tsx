import { useLayoutEffect, useRef, type ReactNode } from "react";
const phone = matchMedia("(max-width: 760px)");
export function MapPanel({
  id,
  title,
  children,
  expandOn,
}: {
  id?: string;
  title: string;
  children: ReactNode;
  expandOn?: string;
}) {
  const panel = useRef<HTMLDetailsElement>(null);
  useLayoutEffect(() => {
    const element = panel.current!;
    let mobileOpen = false;
    function update() {
      if (!phone.matches) mobileOpen = element.open;
      element.open = !phone.matches || mobileOpen;
    }
    update();
    phone.addEventListener("change", update);
    return () => phone.removeEventListener("change", update);
  }, []);
  useLayoutEffect(() => {
    if (expandOn) panel.current!.open = true;
  }, [expandOn]);
  return (
    <details id={id} ref={panel} className="collapsible-map">
      <summary>{title}</summary>
      {children}
    </details>
  );
}
