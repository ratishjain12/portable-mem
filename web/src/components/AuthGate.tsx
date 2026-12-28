import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Brain, KeyRound, Loader2, LogIn } from "lucide-react";
import { createContext, useContext, useState, type ReactNode } from "react";
import { api, ApiError, type Me } from "../api";
import { Card, ErrorBox } from "./ui";

const MeContext = createContext<Me | null>(null);

export function useMe(): Me {
  return useContext(MeContext)!;
}

/** Renders children only for a signed-in user (always, in local mode). Any
 * 401 elsewhere invalidates "me" (see main.tsx), which lands back here. */
export function AuthGate({ children }: { children: ReactNode }) {
  const me = useQuery({ queryKey: ["me"], queryFn: api.me, retry: false, staleTime: 60_000 });

  if (me.isPending) {
    return (
      <div className="flex min-h-screen items-center justify-center text-zinc-400">
        <Loader2 className="animate-spin" />
      </div>
    );
  }
  if (me.error instanceof ApiError && me.error.status === 401) return <SignIn />;
  if (me.isError) {
    return (
      <div className="mx-auto max-w-md p-8">
        <ErrorBox error={me.error} />
      </div>
    );
  }
  return <MeContext.Provider value={me.data}>{children}</MeContext.Provider>;
}

function SignIn() {
  const config = useQuery({ queryKey: ["auth-config"], queryFn: api.authConfig });
  const queryClient = useQueryClient();
  const [token, setToken] = useState("");
  const login = useMutation({
    mutationFn: () => api.tokenLogin(token.trim()),
    onSuccess: () => queryClient.invalidateQueries(),
  });
  const methods = config.data?.methods ?? [];

  return (
    <div className="flex min-h-screen items-center justify-center px-4">
      <div className="w-full max-w-sm">
        <div className="mb-6 flex flex-col items-center text-center">
          <div className="mb-3 flex size-10 items-center justify-center rounded-xl bg-zinc-900 text-white dark:bg-white dark:text-zinc-900">
            <Brain size={20} />
          </div>
          <h1 className="text-lg font-semibold tracking-tight">Sign in to portable-mem</h1>
          <p className="mt-1 text-sm text-zinc-500">Your agents' memory, in one place.</p>
        </div>
        <Card className="space-y-4 p-5">
          {methods.includes("oidc") && (
            <a
              href="/auth/login"
              className="flex w-full items-center justify-center gap-2 rounded-lg bg-zinc-900 px-3 py-2 text-sm font-medium text-white hover:bg-zinc-800 dark:bg-white dark:text-zinc-900 dark:hover:bg-zinc-200"
            >
              <LogIn size={16} /> Continue with single sign-on
            </a>
          )}
          {methods.includes("oidc") && methods.includes("token") && (
            <div className="flex items-center gap-3 text-xs text-zinc-400">
              <div className="h-px flex-1 bg-zinc-200 dark:bg-zinc-800" /> or <div className="h-px flex-1 bg-zinc-200 dark:bg-zinc-800" />
            </div>
          )}
          {methods.includes("token") && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                login.mutate();
              }}
              className="space-y-2"
            >
              <label className="block text-xs font-medium text-zinc-500" htmlFor="token">
                Personal API token
              </label>
              <div className="relative">
                <KeyRound size={15} className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-zinc-400" />
                <input
                  id="token"
                  type="password"
                  autoComplete="off"
                  value={token}
                  onChange={(e) => setToken(e.target.value)}
                  placeholder="pm_…"
                  className="w-full rounded-lg border border-zinc-200 bg-white py-2 pr-3 pl-9 font-mono text-sm outline-none focus:border-zinc-400 dark:border-zinc-700 dark:bg-zinc-900"
                />
              </div>
              <button
                type="submit"
                disabled={!token.trim() || login.isPending}
                className="flex w-full items-center justify-center gap-2 rounded-lg border border-zinc-200 px-3 py-2 text-sm font-medium hover:bg-zinc-50 disabled:opacity-50 dark:border-zinc-700 dark:hover:bg-zinc-800"
              >
                {login.isPending && <Loader2 size={14} className="animate-spin" />}
                Sign in with token
              </button>
              {login.isError && <p className="text-xs text-red-600">That token isn't valid, or it's read-only.</p>}
              <p className="text-xs text-zinc-500">
                Create one with <code>portable-mem token create --agent dashboard</code>.
              </p>
            </form>
          )}
          {config.isError && <ErrorBox error={config.error} />}
        </Card>
      </div>
    </div>
  );
}
