import { useInfiniteQuery } from "@tanstack/react-query";
import { Activity as ActivityIcon, List, Loader2, Plus, Search, Trash2, type LucideIcon } from "lucide-react";
import { Link } from "react-router";
import { api, type Activity } from "../api";
import { integrationPath, plural, projectName, projectPath } from "../lib/format";
import { Button, Card, Chip, Empty, ErrorBox, Skeleton, Time } from "./ui";

const TOOLS: Record<string, { icon: LucideIcon; verb: string; tone: string }> = {
  remember: { icon: Plus, verb: "saved a memory", tone: "bg-emerald-50 text-emerald-600 dark:bg-emerald-500/10 dark:text-emerald-400" },
  recall: { icon: Search, verb: "recalled", tone: "bg-sky-50 text-sky-600 dark:bg-sky-500/10 dark:text-sky-400" },
  list_memories: { icon: List, verb: "listed memories", tone: "bg-zinc-100 text-zinc-600 dark:bg-zinc-800 dark:text-zinc-300" },
  forget: { icon: Trash2, verb: "forgot a memory", tone: "bg-red-50 text-red-600 dark:bg-red-500/10 dark:text-red-400" },
};

export function ActivityRow({ activity: a, showAgent = true }: { activity: Activity; showAgent?: boolean }) {
  const tool = TOOLS[a.tool] ?? { icon: ActivityIcon, verb: a.tool, tone: TOOLS.list_memories.tone };
  const Icon = tool.icon;
  return (
    <li className="flex items-start gap-3 px-4 py-3">
      <div className={`mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-full ${tool.tone}`}>
        <Icon size={14} />
      </div>
      <div className="min-w-0 flex-1 text-sm">
        <p className="leading-relaxed">
          {showAgent && (
            <Link to={integrationPath(a.agent)} className="font-medium hover:underline">
              {a.agent}
            </Link>
          )}{" "}
          <span className="text-zinc-600 dark:text-zinc-300">{tool.verb}</span>
          {a.tool === "recall" && a.detail && <span className="font-medium"> “{a.detail}”</span>}
          {a.tool === "recall" && a.results != null && (
            <span className="text-zinc-500"> → {plural(a.results, "result")}</span>
          )}
          {a.tool === "forget" && a.results === 0 && <span className="text-zinc-500"> (not found)</span>}
        </p>
        <div className="mt-1 flex items-center gap-1.5 text-xs text-zinc-500 dark:text-zinc-400">
          {a.scope && <Chip to={projectPath(a.scope)}>{projectName(a.scope)}</Chip>}
          <Time iso={a.at} />
        </div>
      </div>
    </li>
  );
}

export function ActivityFeed({ agent, limit = 30 }: { agent?: string; limit?: number }) {
  const activity = useInfiniteQuery({
    queryKey: ["activity", agent ?? null],
    queryFn: ({ pageParam }) => api.activity(agent, pageParam, limit),
    initialPageParam: null as number | null,
    getNextPageParam: (last) => last.next_cursor,
  });
  const items = activity.data?.pages.flatMap((p) => p.items) ?? [];

  if (activity.isError) return <ErrorBox error={activity.error} />;
  return (
    <>
      <Card>
        {activity.isPending ? (
          <div className="space-y-3 p-4">
            {Array.from({ length: 4 }, (_, i) => (
              <Skeleton key={i} className="h-8" />
            ))}
          </div>
        ) : items.length === 0 ? (
          <Empty icon={<ActivityIcon size={28} strokeWidth={1.5} />} title="No activity yet">
            Every tool call an agent makes over MCP is logged here.
          </Empty>
        ) : (
          <ul className="divide-y divide-zinc-100 dark:divide-zinc-800">
            {items.map((a) => (
              <ActivityRow key={a.id} activity={a} showAgent={!agent} />
            ))}
          </ul>
        )}
      </Card>
      {activity.hasNextPage && (
        <div className="mt-4 flex justify-center">
          <Button onClick={() => activity.fetchNextPage()} disabled={activity.isFetchingNextPage}>
            {activity.isFetchingNextPage && <Loader2 size={14} className="animate-spin" />}
            Load more
          </Button>
        </div>
      )}
    </>
  );
}
