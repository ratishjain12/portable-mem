import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Activity, BookOpen, Brain, FolderKanban, KeyRound, LayoutDashboard, LogOut, Plug } from "lucide-react";
import { api } from "../api";
import { useMe } from "./AuthGate";
import { NavLink, Outlet } from "react-router";
import { cx } from "./ui";

const NAV = [
  { to: "/", label: "Overview", icon: LayoutDashboard, end: true },
  { to: "/projects", label: "Projects", icon: FolderKanban },
  { to: "/memories", label: "Memories", icon: Brain },
  { to: "/facts", label: "Facts", icon: BookOpen },
  { to: "/integrations", label: "Integrations", icon: Plug },
  { to: "/activity", label: "Activity", icon: Activity },
  { to: "/tokens", label: "Access tokens", icon: KeyRound },
];

function Account() {
  const me = useMe();
  const queryClient = useQueryClient();
  const logout = useMutation({ mutationFn: api.logout, onSuccess: () => queryClient.invalidateQueries() });

  if (me.auth === "none") {
    return <div className="px-2 text-xs text-zinc-400">Local mode · no sign-in</div>;
  }
  return (
    <div className="flex items-center gap-2 px-2">
      <div className="min-w-0 flex-1">
        <div className="truncate text-sm font-medium">{me.user.name ?? me.user.email ?? me.user.id}</div>
        {me.user.email && me.user.name && <div className="truncate text-xs text-zinc-500">{me.user.email}</div>}
      </div>
      <button
        type="button"
        onClick={() => logout.mutate()}
        aria-label="Sign out"
        title="Sign out"
        className="rounded-md p-1.5 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-900 dark:hover:bg-zinc-800 dark:hover:text-white"
      >
        <LogOut size={15} />
      </button>
    </div>
  );
}

export function Layout() {
  return (
    <div className="flex min-h-screen">
      <aside className="sticky top-0 hidden h-screen w-56 shrink-0 flex-col border-r border-zinc-200 bg-white px-3 py-5 md:flex dark:border-zinc-800 dark:bg-zinc-900">
        <div className="mb-6 flex items-center gap-2 px-2">
          <div className="flex size-7 items-center justify-center rounded-lg bg-zinc-900 text-white dark:bg-white dark:text-zinc-900">
            <Brain size={16} />
          </div>
          <span className="font-semibold tracking-tight">portable-mem</span>
        </div>
        <nav className="flex flex-col gap-0.5">
          {NAV.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className={({ isActive }) =>
                cx(
                  "flex items-center gap-2.5 rounded-md px-2 py-1.5 text-sm transition",
                  isActive
                    ? "bg-zinc-100 font-medium text-zinc-900 dark:bg-zinc-800 dark:text-white"
                    : "text-zinc-600 hover:bg-zinc-50 hover:text-zinc-900 dark:text-zinc-400 dark:hover:bg-zinc-800/60 dark:hover:text-white",
                )
              }
            >
              <Icon size={16} strokeWidth={1.75} />
              {label}
            </NavLink>
          ))}
        </nav>
        <div className="mt-auto space-y-3 border-t border-zinc-100 pt-4 dark:border-zinc-800">
          <Account />
          <a href="/docs" className="block px-2 text-xs text-zinc-400 hover:text-zinc-600 dark:hover:text-zinc-200">
            API docs
          </a>
        </div>
      </aside>

      <div className="min-w-0 flex-1">
        <nav className="flex gap-1 overflow-x-auto border-b border-zinc-200 bg-white px-3 py-2 md:hidden dark:border-zinc-800 dark:bg-zinc-900">
          {NAV.map(({ to, label, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className={({ isActive }) =>
                cx("whitespace-nowrap rounded-md px-2.5 py-1 text-sm", isActive ? "bg-zinc-100 font-medium dark:bg-zinc-800" : "text-zinc-500")
              }
            >
              {label}
            </NavLink>
          ))}
        </nav>
        <main className="mx-auto max-w-6xl px-4 py-8 sm:px-8">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
