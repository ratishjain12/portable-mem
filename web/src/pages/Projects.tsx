import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, FolderKanban, Globe } from "lucide-react";
import { Link, useParams } from "react-router";
import { api } from "../api";
import { MemoryBrowser } from "../components/MemoryBrowser";
import { Card, Chip, Empty, ErrorBox, KindBar, PageHeader, Skeleton, Time } from "../components/ui";
import { integrationPath, KIND_LABELS, KINDS, memoriesLabel, projectName, projectPath } from "../lib/format";

export function ProjectsPage() {
  const projects = useQuery({ queryKey: ["projects"], queryFn: api.projects });

  return (
    <>
      <PageHeader
        title="Projects"
        subtitle={
          <>
            Each memory belongs to a scope: <code className="text-xs">global</code> applies everywhere,{" "}
            <code className="text-xs">project:&lt;name&gt;</code> to one project.
          </>
        }
      />
      {projects.isError ? (
        <ErrorBox error={projects.error} />
      ) : projects.isPending ? (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {Array.from({ length: 3 }, (_, i) => (
            <Skeleton key={i} className="h-36 rounded-xl" />
          ))}
        </div>
      ) : projects.data.length === 0 ? (
        <Card>
          <Empty icon={<FolderKanban size={28} strokeWidth={1.5} />} title="No projects yet">
            Projects appear as soon as an agent saves a memory with a scope.
          </Empty>
        </Card>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {projects.data.map((p) => (
            <Link key={p.scope} to={projectPath(p.scope)}>
              <Card className="h-full p-4 transition hover:border-zinc-300 dark:hover:border-zinc-700">
                <div className="flex items-center gap-2">
                  {p.scope === "global" ? (
                    <Globe size={16} className="text-zinc-400" />
                  ) : (
                    <FolderKanban size={16} className="text-zinc-400" />
                  )}
                  <span className="truncate font-medium">{projectName(p.scope)}</span>
                </div>
                <div className="mt-1 text-xs text-zinc-500">
                  {memoriesLabel(p.total)} · active <Time iso={p.last_at} />
                </div>
                <div className="mt-4">
                  <KindBar kinds={p.kinds} />
                </div>
                <div className="mt-2 flex gap-3 text-xs text-zinc-500 tabular-nums">
                  {KINDS.map((k) => (
                    <span key={k}>
                      {p.kinds[k]} {KIND_LABELS[k].many.toLowerCase()}
                    </span>
                  ))}
                </div>
                <div className="mt-3 flex flex-wrap gap-1">
                  {p.agents.map((a) => (
                    <Chip key={a}>{a}</Chip>
                  ))}
                </div>
              </Card>
            </Link>
          ))}
        </div>
      )}
    </>
  );
}

export function ProjectPage() {
  const scope = useParams().scope!;
  const projects = useQuery({ queryKey: ["projects"], queryFn: api.projects });
  const project = projects.data?.find((p) => p.scope === scope);

  return (
    <>
      <Link to="/projects" className="mb-4 inline-flex items-center gap-1 text-xs text-zinc-500 hover:text-zinc-900 dark:hover:text-white">
        <ArrowLeft size={12} /> Projects
      </Link>
      <PageHeader
        title={projectName(scope)}
        subtitle={
          project ? (
            <>
              {memoriesLabel(project.total)} · since <Time iso={project.first_at} /> · last active <Time iso={project.last_at} />
            </>
          ) : (
            <code className="text-xs">{scope}</code>
          )
        }
      >
        {project && (
          <div className="flex flex-wrap items-center gap-1 text-xs text-zinc-500">
            Written by
            {project.agents.map((a) => (
              <Chip key={a} to={integrationPath(a)}>
                {a}
              </Chip>
            ))}
          </div>
        )}
      </PageHeader>
      {scope !== "global" && (
        <p className="mb-4 text-xs text-zinc-500">
          Showing this project only. Agents working here also recall <Link to={projectPath("global")} className="underline">global</Link> memories.
        </p>
      )}
      <MemoryBrowser fixed={{ scope }} />
    </>
  );
}
