import { cn } from "cn";
import { useEffect, useLayoutEffect, useState, useSyncExternalStore } from "react";
import { createRoot } from "react-dom/client";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Button } from "@/components/ui/button";
import { get, message } from "./api";
import { clearNotice, notice, notify } from "./state";
import { usePoll } from "./usePoll";
import { load } from "./draft";
import { Room } from "./Room";
import { Timeline } from "./Timeline";
import { Stands } from "./Stands";
import { Release } from "./Release";
import { DeviceBanner, DeviceTest, useDeviceTest } from "./DeviceTest";
import type { Inventory } from "./model";
import "./manager.css";

const sections = ["Room", "Timeline", "Stands", "Release"];
function section() {
  const name = location.hash.slice(1);
  return sections.some((label) => label.toLowerCase() === name) ? name : "room";
}
function subscribe(change: () => void) {
  window.addEventListener("hashchange", change);
  return () => window.removeEventListener("hashchange", change);
}
const dark = matchMedia("(prefers-color-scheme: dark)");
function Theme() {
  const [choice, choose] = useState(() => document.documentElement.dataset.theme ?? "system");
  useLayoutEffect(() => {
    function apply() {
      delete document.documentElement.dataset.systemDark;
      document.documentElement.dataset.theme =
        choice === "system" ? (dark.matches ? "dark" : "light") : choice;
    }
    apply();
    dark.addEventListener("change", apply);
    return () => dark.removeEventListener("change", apply);
  }, [choice]);
  return (
    <label className="flex items-center gap-2">
      <span className="max-sm:sr-only">Theme</span>
      <select
        value={choice}
        onChange={(e) => {
          const next = e.target.value;
          choose(next);
          try {
            if (next === "system") localStorage.removeItem("manager.theme");
            else localStorage.setItem("manager.theme", next);
          } catch {
            notify("Theme changed for this page. Browser storage is unavailable.");
          }
        }}
      >
        <option value="system">System</option>
        <option value="light">Light</option>
        <option value="dark">Dark</option>
      </select>
    </label>
  );
}
function Notice() {
  const current = notice.useValue();
  return (
    <div id="notice" className="notice" hidden={!current}>
      <span role="status" id="notice-text">
        {current?.text}
      </span>
      <Button variant="notice" id="notice-dismiss" onClick={() => notice.set(null)}>
        Dismiss
      </Button>
    </div>
  );
}
function App() {
  const tab = useSyncExternalStore(subscribe, section);
  const [inventory, setInventory] = useState<Inventory>();
  const device = useDeviceTest();
  const stands = tab === "stands",
    timeline = tab === "timeline";
  const refresh = usePoll(
    stands || tab === "room" ? tab : null,
    stands ? 2000 : 0,
    () => get<Inventory>("/api/stands"),
    (data) => {
      setInventory(data);
      clearNotice("stands");
    },
    (error) => notify(`Can't load the stands: ${message(error)}`, "stands"),
  );
  useEffect(() => {
    if (tab !== "release") void load().catch((e) => notify(`Can't load the draft: ${message(e)}`));
  }, [tab]);
  const [selected, select] = useState(0);
  const room = <Room stands={inventory?.stands ?? []} selected={selected} select={select} compact={stands} />;
  return (
    <Tabs
      value={tab}
      onValueChange={(name) => {
        if (typeof name === "string") location.hash = name;
      }}
    >
      <header className="mast">
        <div className="mx-auto max-w-[1248px]">
          <div className="mb-2 flex items-center justify-between gap-2">
            <h1 className="display">Phosphor Phreak</h1>
            <Theme />
          </div>
          <TabsList aria-label="Sections" activateOnFocus className="max-sm:justify-between">
            {sections.map((label) => (
              <TabsTrigger key={label} value={label.toLowerCase()}>
                {label}
              </TabsTrigger>
            ))}
          </TabsList>
        </div>
      </header>
      <DeviceBanner device={device} />
      <Notice />
      <main className="mx-auto max-w-[1280px] px-4 pt-3 pb-8">
        {sections.map((label) => {
          const name = label.toLowerCase();
          return (
            <TabsContent key={name} value={name} keepMounted>
              <section id={name} className={cn(name === "release" && "max-w-[960px]")}>
                <h2 className="section">{label}</h2>
                {name === "room" && tab === "room" && room}
                {name === "stands" && (
                  <Stands active={stands} inventory={inventory} refresh={refresh}>
                    {stands && room}
                  </Stands>
                )}
                {name === "timeline" && (
                  <>
                    <DeviceTest device={device} />
                    <Timeline active={timeline} />
                  </>
                )}
                {name === "release" && tab === "release" && <Release />}
              </section>
            </TabsContent>
          );
        })}
      </main>
    </Tabs>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
