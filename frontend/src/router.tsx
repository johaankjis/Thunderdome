import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';

export interface RouteLocation {
  pathname: string;
  search: string;
}

interface RouterContextValue {
  location: RouteLocation;
  navigate: (to: string, options?: { replace?: boolean }) => void;
}

const RouterContext = createContext<RouterContextValue | null>(null);

function parsePath(input: string): RouteLocation {
  const url = new URL(input, 'http://thunderdome.local');
  return {
    pathname: url.pathname || '/',
    search: url.search || '',
  };
}

function currentWindowLocation(): RouteLocation {
  return {
    pathname: window.location.pathname || '/',
    search: window.location.search || '',
  };
}

export interface RouterProviderProps {
  initialPath?: string;
  children: React.ReactNode;
}

export function RouterProvider({ initialPath, children }: RouterProviderProps) {
  const isMemoryMode = initialPath !== undefined;
  const [location, setLocation] = useState<RouteLocation>(() =>
    initialPath !== undefined ? parsePath(initialPath) : currentWindowLocation(),
  );

  useEffect(() => {
    if (isMemoryMode) {
      return;
    }
    const handlePopState = () => {
      setLocation(currentWindowLocation());
    };
    window.addEventListener('popstate', handlePopState);
    return () => {
      window.removeEventListener('popstate', handlePopState);
    };
  }, [isMemoryMode]);

  const navigate = useCallback(
    (to: string, options?: { replace?: boolean }) => {
      const next = parsePath(to);
      if (!isMemoryMode) {
        const fullPath = `${next.pathname}${next.search}`;
        if (options?.replace) {
          window.history.replaceState(null, '', fullPath);
        } else {
          window.history.pushState(null, '', fullPath);
        }
        window.scrollTo({ top: 0, behavior: 'auto' });
      }
      setLocation(next);
    },
    [isMemoryMode],
  );

  const value = useMemo(() => ({ location, navigate }), [location, navigate]);

  return <RouterContext.Provider value={value}>{children}</RouterContext.Provider>;
}

export function useRouter(): RouterContextValue {
  const ctx = useContext(RouterContext);
  if (!ctx) {
    throw new Error('useRouter must be used inside RouterProvider');
  }
  return ctx;
}

export interface LinkProps extends Omit<React.AnchorHTMLAttributes<HTMLAnchorElement>, 'href'> {
  to: string;
  replace?: boolean;
}

export function Link({ to, replace, onClick, children, ...rest }: LinkProps) {
  const { navigate } = useRouter();

  const handleClick = (event: React.MouseEvent<HTMLAnchorElement>) => {
    onClick?.(event);
    if (
      event.defaultPrevented ||
      event.button !== 0 ||
      event.metaKey ||
      event.ctrlKey ||
      event.shiftKey ||
      event.altKey ||
      rest.target === '_blank'
    ) {
      return;
    }
    event.preventDefault();
    navigate(to, { replace });
  };

  return (
    <a href={to} onClick={handleClick} {...rest}>
      {children}
    </a>
  );
}

export type MatchedRoute =
  | { name: 'home' }
  | { name: 'fight'; fightId: string }
  | { name: 'replays' }
  | { name: 'scoreboard' }
  | { name: 'owner' }
  | { name: 'preview' }
  | { name: 'not_found'; pathname: string };

export function matchRoute(pathname: string): MatchedRoute {
  const normalized = pathname.length > 1 && pathname.endsWith('/') ? pathname.slice(0, -1) : pathname;
  if (normalized === '' || normalized === '/') {
    return { name: 'home' };
  }
  if (normalized === '/replays') {
    return { name: 'replays' };
  }
  if (normalized === '/scoreboard') {
    return { name: 'scoreboard' };
  }
  if (normalized === '/owner') {
    return { name: 'owner' };
  }
  if (normalized === '/preview') {
    return { name: 'preview' };
  }
  const fightMatch = /^\/fights\/([^/]+)$/.exec(normalized);
  if (fightMatch && fightMatch[1]) {
    try {
      return { name: 'fight', fightId: decodeURIComponent(fightMatch[1]) };
    } catch {
      return { name: 'fight', fightId: fightMatch[1] };
    }
  }
  return { name: 'not_found', pathname: normalized };
}
