import { Component, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { MoonIcon, SunIcon } from "lucide-react";
import { Accordion, AccordionChevron, AccordionContent, AccordionItem, AccordionTrigger } from "@/components/ui/accordion";
import { Badge } from "@/components/ui/badge";
import { IconButton } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { eventName, NAMES, solidColor, soon, stage, stages, tagsOf, timeline, when } from "./format";
import "./index.css";

function ThemeButton({ className }) {
  const [dark, setDark] = useState(() => document.documentElement.classList.contains("dark"));
  const label = `Switch to ${dark ? "light" : "dark"} mode`;
  const flip = () => {
    document.documentElement.classList.toggle("dark", !dark);
    try { localStorage.setItem("theme", dark ? "light" : "dark"); } catch { /* private window: not remembered */ }
    setDark(!dark);
  };
  return <IconButton className={className} aria-label={label} title={label} onClick={flip}>{dark ? <SunIcon /> : <MoonIcon />}</IconButton>;
}

const Tags = ({ tags, className }) => (
  <span className={cn("flex flex-wrap gap-1.5", className)}>
    {tags.map((t) => <Badge key={t.name + t.color} variant="tag" style={{ "--tc": solidColor(t.color) }}>{t.name}</Badge>)}
  </span>
);

const DOT = {
  now: "bg-primary ring-4 ring-primary/20",
  done: "bg-muted-foreground",
  goal: "border-2 border-(--ready) bg-card",
  estimate: "border-[1.5px] border-muted-foreground bg-card",
};

function Timeline({ steps }) {
  if (!steps.length) return <p className="text-muted-foreground">No tracking yet</p>;
  return (
    <ol>
      {steps.map((s, n) => (
        <li key={n} className="relative pb-3.5 pl-[22px] last:pb-0" aria-current={s.kind === "now" ? "step" : undefined}>
          <span aria-hidden className={cn("absolute top-1.5 left-[3px] size-[9px] rounded-full", DOT[s.kind])} />
          {n < steps.length - 1 && <span aria-hidden className="absolute top-[19px] -bottom-0.5 left-[7px] w-px bg-border" />}
          <span className={cn("block", s.kind === "now" && "font-semibold", s.kind === "estimate" && "text-muted-foreground", s.kind === "goal" && "font-semibold text-(--ready)")}>{s.name}</span>
          <span className="text-[13px] text-muted-foreground">{s.time}</span>
        </li>
      ))}
    </ol>
  );
}

/** The five stages. Ready, the one to wait for, stays green. */
function Stages({ item, color }) {
  const { at } = stages(item);
  return (
    <span className="col-span-full mt-2 grid grid-cols-5 gap-x-1 text-[11px] font-normal text-muted-foreground" aria-hidden>
      {NAMES.map((name, n) => (
        <span key={name} className="min-w-0">
          <span className={cn("mb-1 block h-[5px] rounded-[2px]", n >= at && (n === 3 ? "border border-(--ready)" : "bg-muted-foreground/30"))} style={n < at ? { background: `var(--${color})` } : undefined} />
          <span className={cn("block whitespace-nowrap", n === 3 ? "text-(--ready)" : n === at - 1 && "font-medium text-foreground")}>{name}</span>
        </span>
      ))}
    </span>
  );
}

function Order({ item }) {
  const st = stage(item.stage), ready = soon(item), far = item.stage !== "picked" && stages(item);
  return (
    <AccordionItem value={item.no}>
      <AccordionTrigger className="px-4 py-3.5 sm:px-5 sm:py-4">
        <span className={cn("wrap-anywhere", item.name ? "font-semibold" : "text-muted-foreground")}>{item.name || "Unnamed package"}</span>
        <Badge variant="stage" style={{ "--c": `var(--${st.color})` }}>{st.label}</Badge>
        <AccordionChevron />
        {ready && <span className="col-span-full text-sm">Ready: {ready.line}</span>}
        {item.stage === "ready" && <span className="col-span-full text-sm text-(--ready)">Can be picked up now</span>}
        {far && <Stages item={item} color={st.color} />}
        {item.latest && !far && (
          <span className="col-span-full text-sm text-muted-foreground group-data-[state=open]:hidden">
            {eventName(item.latest.event)}, {when(item.latest.time)}
          </span>
        )}
      </AccordionTrigger>
      <AccordionContent className="px-4 pt-0.5 pb-[18px] sm:px-5 sm:pb-[22px]">
        <dl className="mb-[18px] grid grid-cols-[auto_1fr] items-center gap-x-4 gap-y-1 [&_dt]:text-muted-foreground">
          <dt>Tracking number</dt><dd className="font-mono text-[13px] wrap-anywhere">{item.no}</dd>
          {ready && <><dt>Ready for pickup</dt><dd>{ready.line}</dd></>}
          {item.eta && <><dt>Expected in Cambodia</dt><dd>Around {when(item.eta, false)}</dd></>}
          <dt>Tags</dt><dd><Tags tags={item.tags} /></dd>
        </dl>
        <Timeline steps={timeline(item)} />
      </AccordionContent>
    </AccordionItem>
  );
}

const Neutral = ({ children }) => (
  <>
    <ThemeButton className="fixed top-[23px] right-2 sm:top-[43px] sm:right-[max(0.5rem,calc(50%-372px))]" />
    <main role="status" className="grid min-h-dvh place-items-center p-6 text-center text-base text-muted-foreground">{children}</main>
  </>
);
const NOTHING = <Neutral>Nothing to show right now</Neutral>;

/** Whatever goes wrong while drawing, visitors only ever see the neutral page. */
class Safe extends Component {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() { return this.state.failed ? NOTHING : this.props.children; }
}

function Page() {
  const [share, setShare] = useState(undefined);
  useEffect(() => {
    const id = /^\/s\/([\w-]+)\/?$/.exec(location.pathname)?.[1];
    if (!id) return setShare(null);
    fetch(`/api/share?id=${id}`, { cache: "no-store" }).then((r) => (r.ok ? r.json() : null)).then(setShare, () => setShare(null));
  }, []);
  if (share === undefined) return <Neutral>Loading</Neutral>;
  if (!share?.items?.length) return NOTHING;
  return (
    <main className="mx-auto max-w-[760px] px-4 pt-7 pb-12 sm:pt-12">
      <header>
        <div className="flex items-start justify-between">
          <h1 className="text-2xl font-semibold tracking-tight sm:text-[28px]">Shared orders</h1>
          <ThemeButton className="-mt-[5px] -mr-2" />
        </div>
        {share.updated && <p className="text-sm text-muted-foreground">Last updated {when(share.updated)} (Cambodia time)</p>}
        <Tags className="mt-3" tags={tagsOf(share.items)} />
      </header>
      <Accordion type="single" collapsible className="mt-5 overflow-hidden rounded-xl border bg-card">
        {share.items.map((i) => <Order key={i.no} item={i} />)}
      </Accordion>
    </main>
  );
}

createRoot(document.getElementById("root"), { onCaughtError() {}, onUncaughtError() {} }).render(<Safe><Page /></Safe>);
