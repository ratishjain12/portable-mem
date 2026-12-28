import { ActivityFeed } from "../components/ActivityFeed";
import { MemoryBrowser } from "../components/MemoryBrowser";
import { PageHeader } from "../components/ui";

export function MemoriesPage() {
  return (
    <>
      <PageHeader title="Memories" subtitle="Facts, events and rules saved by your agents, newest first." />
      <MemoryBrowser />
    </>
  );
}

export function FactsPage() {
  return (
    <>
      <PageHeader
        title="Facts"
        subtitle="Semantic memory: what is true about you and your projects — preferences, decisions, conventions."
      />
      <MemoryBrowser fixed={{ kind: "semantic" }} />
    </>
  );
}

export function ActivityPage() {
  return (
    <>
      <PageHeader title="Activity" subtitle="Every tool call made against this memory layer, by any agent." />
      <ActivityFeed />
    </>
  );
}
