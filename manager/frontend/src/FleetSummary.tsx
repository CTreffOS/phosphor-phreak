import type { ReactNode } from "react";

const icons = {
  usb: "M5 1h2v4h2V1h2v4h2v6h-2v2H9v2H7v-2H5v-2H3V5h2zm0 6v3h1v1h4v-1h1V7z",
  image: "M5 0h2v2h2V0h2v2h3v3h2v2h-2v2h2v2h-2v3h-3v2H9v-2H7v2H5v-2H2v-3H0V9h2V7H0V5h2V2h3zM4 4v8h8V4zm2 2h4v4H6z",
  update: "M4 1h8v2h2v2h2v2h-2V5h-2V3H4v2H2v2H0V5h2V3h2zm1 5h6v2h2v2h-2V8H5v2H3V8h2zm2 5h2v4H7z",
};

export function FleetSummary({ icon, title, children }: {
  icon: keyof typeof icons;
  title: string;
  children: ReactNode;
}) {
  return (
    <summary>
      <svg width="20" height="20" viewBox="0 0 16 16" aria-hidden="true">
        <path fill="currentColor" fillRule="evenodd" d={icons[icon]} />
      </svg>
      <span>{title}</span>
      <span className="fleet-reading">{children}</span>
    </summary>
  );
}
