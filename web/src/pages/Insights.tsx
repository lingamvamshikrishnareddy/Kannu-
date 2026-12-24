import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { dayLabel, type Insights as Data } from "../../../shared/types";
import { api } from "../api";
import { useCatalog } from "../session";
import { Empty, Load, Tabs } from "../ui";

function Bars({ title, unit, data }: { title: string; unit: string; data: { label: string; value: number }[] }) {
  const top = Math.max(1, ...data.map((d) => d.value));
  const total = data.reduce((n, d) => n + d.value, 0);
  const best = data.reduce((a, b) => (b.value > a.value ? b : a), data[0]);
  const text = total ? `${total} ${unit} in total. Most: ${best.label}, ${best.value}.` : "Nothing in this period.";
  return (
    <figure className="panel" style={{ margin: 0 }}>
      <figcaption><h3>{title}</h3><p className="soft num" style={{ marginBottom: 12 }}>{text}</p></figcaption>
      <div className="bars" role="img" aria-label={`${title}. ${text}`}>
        {data.map((d) => <div key={d.label} title={`${d.label}: ${d.value} ${unit}`} style={{ height: `${(d.value / top) * 100}%` }} />)}
      </div>
      <div className="bar-ends"><span>{data[0].label}</span><span>{data.at(-1)!.label}</span></div>
    </figure>
  );
}

function Meter({ title, rows }: { title: string; rows: [string, number][] }) {
  const top = Math.max(1, ...rows.map((r) => r[1]));
  return (
    <section className="panel stack"><h3>{title}</h3>
      <div className="meter">{rows.map(([name, n]) => (
        <div key={name} style={{ display: "contents" }}><span>{name}</span><i style={{ width: `${(n / top) * 100}%` }} /><span className="num">{n}</span></div>
      ))}</div></section>
  );
}

export default function Insights() {
  const [days, setDays] = useState<"7" | "30" | "90">("7");
  const catalog = useCatalog();
  const q = useQuery({ queryKey: ["insights", days], queryFn: () => api<Data>(`/insights?days=${days}`) });
  const name = (k: string) => catalog.data?.kinds[k]?.label ?? (k === "connector" ? "Connector offline" : k);
  return (
    <>
      <div className="head"><div><h1>Insights</h1></div>
        <Tabs label="Period" value={days} onChange={setDays} options={[["7", "7 days"], ["30", "30 days"], ["90", "90 days"]]} /></div>
      <Load q={q}>
        {(d) => {
          const people = d.days.some((x) => x.entered || x.exited);
          const cars = d.days.some((x) => x.vehicles);
          const looked = (d.status.confirmed ?? 0) + (d.status.dismissed ?? 0);
          const byDay = (k: "alerts" | "entered" | "vehicles") => d.days.map((x) => ({ label: dayLabel(x.day), value: x[k] }));
          const byHour = (k: "alerts" | "entered" | "vehicles") =>
            d.hours.map((x) => ({ label: `${String(x.hour).padStart(2, "0")}:00`, value: x[k] }));
          if (!d.kinds.length && !people && !cars)
            return <Empty title="Nothing to show yet"><p>Alerts and counts of people and vehicles add up here. To count people, add the
              rule "Count across a line" to the camera at your door.</p></Empty>;
          return (
            <div className="stack">
              <div className="cols" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(min(380px, 100%), 1fr))" }}>
                <Bars title="Alerts by day" unit="alerts" data={byDay("alerts")} />
                <Bars title="Alerts by hour of the day" unit="alerts" data={byHour("alerts")} />
                {people && <><Bars title="People coming in by day" unit="people" data={byDay("entered")} />
                  <Bars title="People coming in by hour" unit="people" data={byHour("entered")} /></>}
                {cars && <><Bars title="Vehicles by day" unit="vehicles" data={byDay("vehicles")} />
                  <Bars title="Vehicles by hour" unit="vehicles" data={byHour("vehicles")} /></>}
                {d.kinds.length > 0 && <Meter title="Alerts by kind" rows={d.kinds.map(([k, n]) => [name(k), n])} />}
                {d.cameras.length > 0 && <Meter title="Alerts by camera" rows={d.cameras} />}
              </div>
              {looked > 0 && <p className="soft num">Of {looked} alerts someone looked at, {d.status.dismissed ?? 0} were false alarms.
                If a rule gives many, make its area smaller, its time longer or its sensitivity lower.</p>}
            </div>
          );
        }}
      </Load>
    </>
  );
}
