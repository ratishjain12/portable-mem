import { useQuery } from "@tanstack/react-query";
import { ArrowRight } from "lucide-react";
import { Link } from "react-router";
import { api } from "../api";
import { ActivityRow } from "../components/ActivityFeed";
import { Card, Empty, ErrorBox, KindBar, PageHeader, SectionTitle, Skeleton, Stat, Time } from "../components/ui";
import { KIND_LABELS, KINDS, memoriesLabel, projectName, projectPath } from "../lib/format";

export function OverviewPage() {
  const overview = useQuery({ queryKey: ["overview"], queryFn: api.overview });
  const projects = useQuery({ queryKey: ["projects"], queryFn: api.projects });

  if (overview.isError) return <ErrorBox error={overview.error} />;
  const o = overview.data;

  return (
    <>
      <PageHeader title="Overview" subtitle="Everything your agents remember, across every tool you've connected." />

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        {o ? (
          <>
            <Stat label="Memories" value={o.total} to="/memories" />
            <Stat label="Facts" value={o.kinds.semantic} to="/facts" />
            <Stat label="Events" value={o.kinds.episodic} to="/memories?kind=episodic" />
            <Stat label="Rules" value={o.kinds.procedural} to="/memories?kind=procedural" />
            <Stat label="Projects" value={o.projects} to="/projects" />
            <Stat label="Integrations" value={o.integrations} to="/integrations" />
          </>
        ) : (
          Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="h-20 rounded-xl" />)
        )}
      </div>

      {o && o.total > 0 && (
        <Card className="mt-3 p-4">
          <KindBar kinds={o.kinds} />
          <div className="mt-3 flex flex-wrap gap-4 text-xs text-zinc-500 dark:text-zinc-400">
            {KINDS.map((k) => (
              <span key={k}>
                <span className="font-medium text-zinc-900 dark:text-zinc-100">{KIND_LABELS[k].many}</span> —{" "}
                {k === "semantic" ? "what is true" : k === "episodic" ? "what happened" : "how to work"} ·{" "}
                {Math.round((o.kinds[k] / o.total) * 100)}%
              </span>
            ))}
          </div>
        </Card>
      )}

      <div className="mt-8 grid gap-8 lg:grid-cols-5">
        <section className="lg:col-span-2">
          <SectionTitle
            action={
              <Link to="/projects" className="flex items-center gap-1 text-xs text-zinc-500 hover:text-zinc-900 dark:hover:text-white">
                All <ArrowRight size={12} />
              </Link>
            }
          >
            Recently active projects
          </SectionTitle>
          <Card>
            {projects.isPending ? (
              <div className="space-y-3 p-4">
                <Skeleton className="h-10" />
                <Skeleton className="h-10" />
              </div>
            ) : !projects.data?.length ? (
              <Empty title="No projects yet" />
            ) : (
              <ul className="divide-y divide-zinc-100 dark:divide-zinc-800">
                {projects.data.slice(0, 6).map((p) => (
                  <li key={p.scope}>
                    <Link to={projectPath(p.scope)} className="block px-4 py-3 hover:bg-zinc-50 dark:hover:bg-zinc-800/50">
                      <div className="flex items-baseline justify-between gap-3 text-sm">
                        <span className="truncate font-medium">{projectName(p.scope)}</span>
                        <span className="shrink-0 text-xs text-zinc-500">
                          <Time iso={p.last_at} />
                        </span>
                      </div>
                      <div className="mt-2 flex items-center gap-3">
                        <div className="flex-1">
                          <KindBar kinds={p.kinds} />
                        </div>
                        <span className="text-xs text-zinc-500 tabular-nums">{memoriesLabel(p.total)}</span>
                      </div>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </section>

        <section className="lg:col-span-3">
          <SectionTitle
            action={
              <Link to="/activity" className="flex items-center gap-1 text-xs text-zinc-500 hover:text-zinc-900 dark:hover:text-white">
                All <ArrowRight size={12} />
              </Link>
            }
          >
            Recent activity
          </SectionTitle>
          <Card>
            {!o ? (
              <div className="space-y-3 p-4">
                <Skeleton className="h-8" />
                <Skeleton className="h-8" />
              </div>
            ) : o.recent_activity.length === 0 ? (
              <Empty title="No activity yet">Connect an agent over MCP and its tool calls show up here.</Empty>
            ) : (
              <ul className="divide-y divide-zinc-100 dark:divide-zinc-800">
                {o.recent_activity.map((a) => (
                  <ActivityRow key={a.id} activity={a} />
                ))}
              </ul>
            )}
          </Card>
        </section>
      </div>
    </>
  );
}
