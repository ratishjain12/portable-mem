import { MutationCache, QueryCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter, Link, RouterProvider } from "react-router";
import { ApiError } from "./api";
import { AuthGate } from "./components/AuthGate";
import { Layout } from "./components/Layout";
import { Empty } from "./components/ui";
import "./index.css";
import { IntegrationPage, IntegrationsPage } from "./pages/Integrations";
import { ActivityPage, FactsPage, MemoriesPage } from "./pages/Memories";
import { OverviewPage } from "./pages/Overview";
import { ProjectPage, ProjectsPage } from "./pages/Projects";
import { TokensPage } from "./pages/Tokens";

// A 401 anywhere (session expired, signed out in another tab) re-checks who
// we are, which sends AuthGate back to the sign-in screen.
// The "me" query itself is skipped: its own 401 would re-trigger it forever.
function onError(error: Error, key?: readonly unknown[]) {
  if (error instanceof ApiError && error.status === 401 && key?.[0] !== "me") {
    queryClient.invalidateQueries({ queryKey: ["me"] });
  }
}

const queryClient: QueryClient = new QueryClient({
  queryCache: new QueryCache({ onError: (error, query) => onError(error, query.queryKey) }),
  mutationCache: new MutationCache({ onError: (error) => onError(error) }),
  // Agents write in the background; refetch on focus picks that up.
  defaultOptions: {
    queries: { staleTime: 10_000, retry: (count, error) => !(error instanceof ApiError && error.status < 500) && count < 1 },
  },
});

const router = createBrowserRouter([
  {
    element: <Layout />,
    children: [
      { path: "/", element: <OverviewPage /> },
      { path: "/projects", element: <ProjectsPage /> },
      { path: "/projects/:scope", element: <ProjectPage /> },
      { path: "/memories", element: <MemoriesPage /> },
      { path: "/facts", element: <FactsPage /> },
      { path: "/integrations", element: <IntegrationsPage /> },
      { path: "/integrations/:agent", element: <IntegrationPage /> },
      { path: "/activity", element: <ActivityPage /> },
      { path: "/tokens", element: <TokensPage /> },
      {
        path: "*",
        element: (
          <Empty title="Page not found">
            <Link to="/" className="underline">
              Back to overview
            </Link>
          </Empty>
        ),
      },
    ],
  },
]);

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <AuthGate>
        <RouterProvider router={router} />
      </AuthGate>
    </QueryClientProvider>
  </StrictMode>,
);
