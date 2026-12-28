import type { Kind } from "../api";

export const KIND_LABELS: Record<Kind, { one: string; many: string }> = {
  semantic: { one: "Fact", many: "Facts" },
  episodic: { one: "Event", many: "Events" },
  procedural: { one: "Rule", many: "Rules" },
};

export const KINDS: Kind[] = ["semantic", "episodic", "procedural"];

export function projectName(scope: string): string {
  return scope.startsWith("project:") ? scope.slice("project:".length) : scope;
}

export function projectPath(scope: string): string {
  return `/projects/${encodeURIComponent(scope)}`;
}

export function integrationPath(agent: string): string {
  return `/integrations/${encodeURIComponent(agent)}`;
}

const relative = new Intl.RelativeTimeFormat(undefined, { numeric: "auto" });
const UNITS: [Intl.RelativeTimeFormatUnit, number][] = [
  ["year", 31_536_000],
  ["month", 2_592_000],
  ["week", 604_800],
  ["day", 86_400],
  ["hour", 3_600],
  ["minute", 60],
];

export function timeAgo(iso: string): string {
  const seconds = (new Date(iso).getTime() - Date.now()) / 1000;
  for (const [unit, size] of UNITS) {
    if (Math.abs(seconds) >= size) return relative.format(Math.round(seconds / size), unit);
  }
  return "just now";
}

export function fullDate(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function plural(n: number, word: string): string {
  return `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;
}

export function memoriesLabel(n: number): string {
  return `${n.toLocaleString()} ${n === 1 ? "memory" : "memories"}`;
}
