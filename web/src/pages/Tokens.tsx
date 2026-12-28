import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Copy, KeyRound, Loader2, Trash2 } from "lucide-react";
import { useState } from "react";
import { api, type ApiToken } from "../api";
import { Button, Card, Chip, Empty, ErrorBox, PageHeader, Skeleton, Time } from "../components/ui";
import { integrationPath } from "../lib/format";

export function TokensPage() {
  const queryClient = useQueryClient();
  const tokens = useQuery({ queryKey: ["tokens"], queryFn: api.tokens });
  const [created, setCreated] = useState<string | null>(null);

  return (
    <>
      <PageHeader
        title="Access tokens"
        subtitle="Personal tokens for agents and scripts. Each is bound to one agent name, so everything it saves is attributed to that agent."
      />

      <CreateToken
        onCreated={(token) => {
          setCreated(token);
          queryClient.invalidateQueries({ queryKey: ["tokens"] });
        }}
      />
      {created && <NewTokenBanner token={created} onDismiss={() => setCreated(null)} />}

      <Card className="mt-6">
        {tokens.isError ? (
          <div className="p-4">
            <ErrorBox error={tokens.error} />
          </div>
        ) : tokens.isPending ? (
          <div className="space-y-3 p-4">
            <Skeleton className="h-10" />
            <Skeleton className="h-10" />
          </div>
        ) : tokens.data.length === 0 ? (
          <Empty icon={<KeyRound size={28} strokeWidth={1.5} />} title="No tokens yet">
            Create one above for each agent that should connect over HTTP.
          </Empty>
        ) : (
          <ul className="divide-y divide-zinc-100 dark:divide-zinc-800">
            {tokens.data.map((t) => (
              <TokenRow key={t.id} token={t} />
            ))}
          </ul>
        )}
      </Card>
    </>
  );
}

function CreateToken({ onCreated }: { onCreated: (token: string) => void }) {
  const [name, setName] = useState("");
  const [agent, setAgent] = useState("");
  const [readOnly, setReadOnly] = useState(false);
  const create = useMutation({
    mutationFn: () => api.createToken({ name: name.trim() || agent.trim(), agent: agent.trim(), read_only: readOnly }),
    onSuccess: ({ token }) => {
      onCreated(token);
      setName("");
      setAgent("");
      setReadOnly(false);
    },
  });
  const input =
    "rounded-lg border border-zinc-200 bg-white px-3 py-2 text-sm outline-none focus:border-zinc-400 dark:border-zinc-700 dark:bg-zinc-900";

  return (
    <Card className="p-4">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          create.mutate();
        }}
        className="flex flex-wrap items-end gap-3"
      >
        <label className="flex flex-col gap-1 text-xs font-medium text-zinc-500">
          Agent
          <input required value={agent} onChange={(e) => setAgent(e.target.value)} placeholder="grok-bot" className={input} />
        </label>
        <label className="flex flex-col gap-1 text-xs font-medium text-zinc-500">
          Label (optional)
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Grok bot on prod" className={input} />
        </label>
        <label className="flex items-center gap-2 py-2 text-sm">
          <input type="checkbox" checked={readOnly} onChange={(e) => setReadOnly(e.target.checked)} />
          Read-only
        </label>
        <button
          type="submit"
          disabled={!agent.trim() || create.isPending}
          className="inline-flex items-center gap-2 rounded-lg bg-zinc-900 px-3 py-2 text-sm font-medium text-white hover:bg-zinc-800 disabled:opacity-50 dark:bg-white dark:text-zinc-900"
        >
          {create.isPending && <Loader2 size={14} className="animate-spin" />}
          Create token
        </button>
      </form>
      {create.isError && <p className="mt-2 text-xs text-red-600">{(create.error as Error).message}</p>}
    </Card>
  );
}

function NewTokenBanner({ token, onDismiss }: { token: string; onDismiss: () => void }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="mt-4 rounded-xl border border-emerald-200 bg-emerald-50 p-4 dark:border-emerald-900 dark:bg-emerald-950">
      <p className="text-sm font-medium text-emerald-900 dark:text-emerald-200">Copy this token now. It won't be shown again.</p>
      <div className="mt-2 flex items-center gap-2">
        <code className="flex-1 truncate rounded-md bg-white px-3 py-2 font-mono text-xs dark:bg-zinc-900">{token}</code>
        <Button
          onClick={() => {
            navigator.clipboard.writeText(token);
            setCopied(true);
          }}
        >
          {copied ? <Check size={14} /> : <Copy size={14} />}
          {copied ? "Copied" : "Copy"}
        </Button>
        <Button variant="ghost" onClick={onDismiss}>
          Done
        </Button>
      </div>
      <p className="mt-2 text-xs text-emerald-800 dark:text-emerald-300">
        Use it as <code>Authorization: Bearer …</code> against <code>/mcp</code>.
      </p>
    </div>
  );
}

function TokenRow({ token: t }: { token: ApiToken }) {
  const queryClient = useQueryClient();
  const [confirming, setConfirming] = useState(false);
  const revoke = useMutation({
    mutationFn: () => api.revokeToken(t.id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["tokens"] }),
  });

  return (
    <li className="flex items-center gap-4 px-4 py-3">
      <KeyRound size={16} className="shrink-0 text-zinc-400" />
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span className="font-medium">{t.name}</span>
          <Chip to={integrationPath(t.agent)}>{t.agent}</Chip>
          {t.read_only && <Chip>read-only</Chip>}
        </div>
        <div className="mt-1 text-xs text-zinc-500">
          <code>{t.prefix}…</code> · created <Time iso={t.created_at} /> ·{" "}
          {t.last_used_at ? (
            <>
              last used <Time iso={t.last_used_at} />
            </>
          ) : (
            "never used"
          )}
        </div>
      </div>
      {confirming ? (
        <div className="flex gap-1">
          <Button variant="danger" onClick={() => revoke.mutate()} disabled={revoke.isPending}>
            {revoke.isPending ? <Loader2 size={14} className="animate-spin" /> : <Trash2 size={14} />}
            Revoke
          </Button>
          <Button variant="ghost" onClick={() => setConfirming(false)}>
            Cancel
          </Button>
        </div>
      ) : (
        <Button variant="ghost" onClick={() => setConfirming(true)}>
          Revoke
        </Button>
      )}
    </li>
  );
}
