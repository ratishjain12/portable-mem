import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Brain, Loader2, Search, Trash2, X } from "lucide-react";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import { api, type Kind, type Memory, type MemoryQuery } from "../api";
import { integrationPath, KIND_LABELS, KINDS, projectName, projectPath } from "../lib/format";
import { Button, Card, Chip, cx, Empty, ErrorBox, KindBadge, Skeleton, Time } from "./ui";

/** Browses memories. `fixed` pins filters for the page it sits on (a project,
 * an agent, facts only); everything else is driven by URL search params. */
export function MemoryBrowser({ fixed = {} }: { fixed?: MemoryQuery }) {
  const [params, setParams] = useSearchParams();
  const query: MemoryQuery = {
    q: params.get("q") ?? undefined,
    kind: fixed.kind ?? ((params.get("kind") as Kind | null) ?? undefined),
    scope: fixed.scope ?? params.get("scope") ?? undefined,
    agent: fixed.agent ?? params.get("agent") ?? undefined,
  };

  function setParam(key: string, value: string | undefined) {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (value) next.set(key, value);
        else next.delete(key);
        return next;
      },
      { replace: true },
    );
  }

  const memories = useInfiniteQuery({
    queryKey: ["memories", query],
    queryFn: ({ pageParam }) => api.memories(query, pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
  });
  const items = memories.data?.pages.flatMap((p) => p.items) ?? [];
  const filtered = Boolean(query.q || (!fixed.kind && query.kind) || (!fixed.scope && query.scope) || (!fixed.agent && query.agent));

  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <SearchBox value={query.q ?? ""} onChange={(q) => setParam("q", q)} />
        {!fixed.scope && <ScopeSelect value={query.scope} onChange={(v) => setParam("scope", v)} />}
        {!fixed.agent && <AgentSelect value={query.agent} onChange={(v) => setParam("agent", v)} />}
      </div>
      {!fixed.kind && <KindTabs value={query.kind} onChange={(v) => setParam("kind", v)} />}

      {memories.isError ? (
        <ErrorBox error={memories.error} />
      ) : (
        <Card>
          {memories.isPending ? (
            <div className="divide-y divide-zinc-100 dark:divide-zinc-800">
              {Array.from({ length: 4 }, (_, i) => (
                <div key={i} className="space-y-2 p-4">
                  <Skeleton className="h-4 w-3/4" />
                  <Skeleton className="h-3 w-1/3" />
                </div>
              ))}
            </div>
          ) : items.length === 0 ? (
            <Empty icon={<Brain size={28} strokeWidth={1.5} />} title={filtered ? "No matching memories" : "No memories yet"}>
              {filtered
                ? "Try a different search or clear the filters."
                : "Memories appear here when a connected agent calls the remember tool."}
            </Empty>
          ) : (
            <ul className="divide-y divide-zinc-100 dark:divide-zinc-800">
              {items.map((m) => (
                <MemoryRow key={m.id} memory={m} showScope={!fixed.scope} showAgent={!fixed.agent} />
              ))}
            </ul>
          )}
        </Card>
      )}

      {query.q && items.length > 0 && (
        <p className="mt-3 text-xs text-zinc-500">Ranked by relevance (keyword + semantic).</p>
      )}
      {memories.hasNextPage && (
        <div className="mt-4 flex justify-center">
          <Button onClick={() => memories.fetchNextPage()} disabled={memories.isFetchingNextPage}>
            {memories.isFetchingNextPage && <Loader2 size={14} className="animate-spin" />}
            Load more
          </Button>
        </div>
      )}
    </div>
  );
}

function MemoryRow({ memory, showScope, showAgent }: { memory: Memory; showScope: boolean; showAgent: boolean }) {
  const queryClient = useQueryClient();
  const [confirming, setConfirming] = useState(false);
  const forget = useMutation({
    mutationFn: () => api.forget(memory.id),
    // Counts on every page depend on this memory, so refresh everything.
    onSuccess: () => queryClient.invalidateQueries(),
  });

  return (
    <li className="group flex gap-4 px-4 py-3.5">
      <div className="min-w-0 flex-1">
        <p className="text-sm leading-relaxed whitespace-pre-wrap break-words">{memory.content}</p>
        <div className="mt-2 flex flex-wrap items-center gap-1.5 text-xs text-zinc-500 dark:text-zinc-400">
          <KindBadge kind={memory.kind} />
          {showScope && <Chip to={projectPath(memory.scope)}>{projectName(memory.scope)}</Chip>}
          {showAgent && memory.agent && <Chip to={integrationPath(memory.agent)}>{memory.agent}</Chip>}
          <span className="px-1">·</span>
          <Time iso={memory.created_at} />
          {memory.score != null && (
            <span className="ml-1 tabular-nums" title="Fused relevance score (RRF)">
              score {memory.score.toFixed(3)}
            </span>
          )}
        </div>
        {forget.isError && <p className="mt-2 text-xs text-red-600">{(forget.error as Error).message}</p>}
      </div>
      <div className="flex shrink-0 items-start gap-1">
        {confirming ? (
          <>
            <Button variant="danger" onClick={() => forget.mutate()} disabled={forget.isPending}>
              {forget.isPending ? <Loader2 size={14} className="animate-spin" /> : <Trash2 size={14} />}
              Forget
            </Button>
            <Button variant="ghost" onClick={() => setConfirming(false)}>
              Cancel
            </Button>
          </>
        ) : (
          <button
            type="button"
            onClick={() => setConfirming(true)}
            aria-label="Forget memory"
            className="rounded-md p-1.5 text-zinc-400 opacity-0 transition group-hover:opacity-100 hover:bg-zinc-100 hover:text-red-600 focus:opacity-100 dark:hover:bg-zinc-800"
          >
            <Trash2 size={15} />
          </button>
        )}
      </div>
    </li>
  );
}

function SearchBox({ value, onChange }: { value: string; onChange: (q: string | undefined) => void }) {
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  useEffect(() => {
    // Each search embeds the query server-side; wait for typing to pause.
    const t = setTimeout(() => text.trim() !== value && onChange(text.trim() || undefined), 300);
    return () => clearTimeout(t);
  }, [text]);

  return (
    <div className="relative min-w-60 flex-1">
      <Search size={15} className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-zinc-400" />
      <input
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder="Search by meaning or keyword…"
        className="w-full rounded-lg border border-zinc-200 bg-white py-2 pr-8 pl-9 text-sm outline-none placeholder:text-zinc-400 focus:border-zinc-400 focus:ring-2 focus:ring-zinc-200 dark:border-zinc-700 dark:bg-zinc-900 dark:focus:ring-zinc-800"
      />
      {text && (
        <button
          type="button"
          onClick={() => setText("")}
          aria-label="Clear search"
          className="absolute top-1/2 right-2 -translate-y-1/2 rounded p-0.5 text-zinc-400 hover:text-zinc-700"
        >
          <X size={14} />
        </button>
      )}
    </div>
  );
}

function Select({
  value,
  onChange,
  placeholder,
  options,
}: {
  value?: string;
  onChange: (v: string | undefined) => void;
  placeholder: string;
  options: { value: string; label: string }[];
}) {
  return (
    <select
      value={value ?? ""}
      onChange={(e) => onChange(e.target.value || undefined)}
      className="rounded-lg border border-zinc-200 bg-white py-2 pr-8 pl-3 text-sm outline-none focus:border-zinc-400 dark:border-zinc-700 dark:bg-zinc-900"
    >
      <option value="">{placeholder}</option>
      {options.map((o) => (
        <option key={o.value} value={o.value}>
          {o.label}
        </option>
      ))}
    </select>
  );
}

function ScopeSelect({ value, onChange }: { value?: string; onChange: (v: string | undefined) => void }) {
  const { data = [] } = useQuery({ queryKey: ["projects"], queryFn: api.projects });
  return (
    <Select
      value={value}
      onChange={onChange}
      placeholder="All projects"
      options={data.map((p) => ({ value: p.scope, label: projectName(p.scope) }))}
    />
  );
}

function AgentSelect({ value, onChange }: { value?: string; onChange: (v: string | undefined) => void }) {
  const { data = [] } = useQuery({ queryKey: ["integrations"], queryFn: api.integrations });
  return (
    <Select
      value={value}
      onChange={onChange}
      placeholder="All agents"
      options={data.filter((i) => i.memories > 0).map((i) => ({ value: i.agent, label: i.agent }))}
    />
  );
}

function KindTabs({ value, onChange }: { value?: Kind; onChange: (v: Kind | undefined) => void }) {
  const tabs: { value?: Kind; label: string }[] = [{ label: "All" }, ...KINDS.map((k) => ({ value: k, label: KIND_LABELS[k].many }))];
  return (
    <div className="mb-4 flex gap-1 border-b border-zinc-200 dark:border-zinc-800">
      {tabs.map((t) => (
        <button
          key={t.label}
          type="button"
          onClick={() => onChange(t.value)}
          className={cx(
            "-mb-px border-b-2 px-3 py-2 text-sm transition",
            value === t.value
              ? "border-zinc-900 font-medium text-zinc-900 dark:border-white dark:text-white"
              : "border-transparent text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200",
          )}
        >
          {t.label}
        </button>
      ))}
    </div>
  );
}
