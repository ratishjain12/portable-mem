import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, Plug } from "lucide-react";
import { Link, useParams } from "react-router";
import { api, type Integration } from "../api";
import { ActivityFeed } from "../components/ActivityFeed";
import { MemoryBrowser } from "../components/MemoryBrowser";
import { Card, Chip, Empty, ErrorBox, KindBar, PageHeader, SectionTitle, Skeleton, Stat, Time } from "../components/ui";
import { integrationPath, projectName, projectPath } from "../lib/format";

function Avatar({ name }: { name: string }) {
  // Stable colour per agent name so the same tool looks the same everywhere.
  const hue = [...name].reduce((h, c) => (h * 31 + c.charCodeAt(0)) % 360, 7);
  return (
    <div
      className="flex size-9 shrink-0 items-center justify-center rounded-lg text-sm font-semibold text-white uppercase"
      style={{ background: `oklch(0.62 0.13 ${hue})` }}
    >
      {name.slice(0, 2)}
    </div>
  );
}

function reads(i: Integration) {
  return (i.tools.recall ?? 0) + (i.tools.list_memories ?? 0);
}

export function IntegrationsPage() {
  const integrations = useQuery({ queryKey: ["integrations"], queryFn: api.integrations });

  return (
    <>
      <PageHeader
        title="Integrations"
        subtitle={
          <>
            Every agent that has used this memory layer, identified by <code className="text-xs">PORTABLE_MEM_AGENT</code> in
            its MCP config.
          </>
        }
      />
      {integrations.isError ? (
        <ErrorBox error={integrations.error} />
      ) : integrations.isPending ? (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {Array.from({ length: 3 }, (_, i) => (
            <Skeleton key={i} className="h-40 rounded-xl" />
          ))}
        </div>
      ) : integrations.data.length === 0 ? (
        <Card>
          <Empty icon={<Plug size={28} strokeWidth={1.5} />} title="No integrations yet">
            Add portable-mem to Claude Code, Cursor or any MCP client; it appears here after its first tool call.
          </Empty>
        </Card>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {integrations.data.map((i) => (
            <Link key={i.agent} to={integrationPath(i.agent)}>
              <Card className="h-full p-4 transition hover:border-zinc-300 dark:hover:border-zinc-700">
                <div className="flex items-center gap-3">
                  <Avatar name={i.agent} />
                  <div className="min-w-0">
                    <div className="truncate font-medium">{i.agent}</div>
                    <div className="text-xs text-zinc-500">
                      last used <Time iso={i.last_seen} />
                    </div>
                  </div>
                </div>
                <dl className="mt-4 grid grid-cols-3 gap-2 text-center">
                  {[
                    ["wrote", i.memories],
                    ["recalls", reads(i)],
                    ["projects", i.scopes.length],
                  ].map(([label, n]) => (
                    <div key={label} className="rounded-lg bg-zinc-50 py-2 dark:bg-zinc-800/60">
                      <dd className="text-base font-semibold tabular-nums">{n}</dd>
                      <dt className="text-xs text-zinc-500">{label}</dt>
                    </div>
                  ))}
                </dl>
                {i.memories > 0 && (
                  <div className="mt-3">
                    <KindBar kinds={i.kinds} />
                  </div>
                )}
              </Card>
            </Link>
          ))}
        </div>
      )}
    </>
  );
}

export function IntegrationPage() {
  const agent = useParams().agent!;
  const integrations = useQuery({ queryKey: ["integrations"], queryFn: api.integrations });
  const i = integrations.data?.find((x) => x.agent === agent);

  return (
    <>
      <Link to="/integrations" className="mb-4 inline-flex items-center gap-1 text-xs text-zinc-500 hover:text-zinc-900 dark:hover:text-white">
        <ArrowLeft size={12} /> Integrations
      </Link>
      <PageHeader
        title={
          <span className="flex items-center gap-3">
            <Avatar name={agent} />
            {agent}
          </span>
        }
        subtitle={
          i && (
            <>
              First seen <Time iso={i.first_seen} /> · last used <Time iso={i.last_seen} />
            </>
          )
        }
      />

      {i && (
        <>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <Stat label="Memories written" value={i.memories} />
            <Stat label="Recalls" value={i.tools.recall ?? 0} />
            <Stat label="Lists" value={i.tools.list_memories ?? 0} />
            <Stat label="Forgets" value={i.tools.forget ?? 0} />
          </div>
          {i.scopes.length > 0 && (
            <div className="mt-4 flex flex-wrap items-center gap-1 text-xs text-zinc-500">
              Wrote to
              {i.scopes.map((s) => (
                <Chip key={s} to={projectPath(s)}>
                  {projectName(s)}
                </Chip>
              ))}
            </div>
          )}
        </>
      )}

      <div className="mt-8 grid gap-8 lg:grid-cols-2">
        <section>
          <SectionTitle>Activity</SectionTitle>
          <ActivityFeed agent={agent} limit={20} />
        </section>
        <section>
          <SectionTitle>Memories written</SectionTitle>
          <MemoryBrowser fixed={{ agent }} />
        </section>
      </div>
    </>
  );
}
