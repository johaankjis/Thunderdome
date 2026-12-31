import { lazy, Suspense } from 'react';
import { Layout } from './components/Layout';
import { LoadingState, NotFoundState } from './components/StatusViews';
import { OwnerTokenProvider } from './lib/ownerAuth';
import { FightPage } from './pages/FightPage';
import { HomePage } from './pages/HomePage';
import { OwnerPage } from './pages/OwnerPage';
import { ReplaysPage } from './pages/ReplaysPage';
import { ScoreboardPage } from './pages/ScoreboardPage';
import { matchRoute, RouterProvider, useRouter } from './router';

// The synthetic preview is only for the owner, so it stays out of the first download.
const PreviewPage = lazy(() =>
  import('./pages/PreviewPage').then((module) => ({ default: module.PreviewPage })),
);

function AppRoutes() {
  const { location } = useRouter();
  const route = matchRoute(location.pathname);

  switch (route.name) {
    case 'home':
      return <HomePage />;
    case 'fight':
      return <FightPage fightId={route.fightId} />;
    case 'replays':
      return <ReplaysPage />;
    case 'scoreboard':
      return <ScoreboardPage />;
    case 'owner':
      return <OwnerPage />;
    case 'preview':
      return (
        <Suspense fallback={<LoadingState message="Loading the preview..." />}>
          <PreviewPage />
        </Suspense>
      );
    case 'not_found':
      return <NotFoundState />;
  }
}

export function App({ initialPath }: { initialPath?: string }) {
  return (
    <OwnerTokenProvider>
      <RouterProvider initialPath={initialPath}>
        <Layout>
          <AppRoutes />
        </Layout>
      </RouterProvider>
    </OwnerTokenProvider>
  );
}
