import React, { createContext, useCallback, useContext, useMemo, useState } from 'react';

interface OwnerTokenContextValue {
  token: string | null;
  setToken: (next: string | null) => void;
  forgetToken: () => void;
}

const OwnerTokenContext = createContext<OwnerTokenContextValue | null>(null);

// Keeps the owner token strictly in React memory for this session.
// Never written to localStorage, sessionStorage, cookies, URLs, or logs.
export function OwnerTokenProvider({ children }: { children: React.ReactNode }) {
  const [token, setTokenState] = useState<string | null>(null);

  const setToken = useCallback((next: string | null) => {
    const cleaned = next ? next.trim() : '';
    setTokenState(cleaned.length > 0 ? cleaned : null);
  }, []);

  const forgetToken = useCallback(() => {
    setTokenState(null);
  }, []);

  const value = useMemo(
    () => ({ token, setToken, forgetToken }),
    [token, setToken, forgetToken],
  );

  return <OwnerTokenContext.Provider value={value}>{children}</OwnerTokenContext.Provider>;
}

export function useOwnerToken(): OwnerTokenContextValue {
  const ctx = useContext(OwnerTokenContext);
  if (!ctx) {
    throw new Error('useOwnerToken must be used inside OwnerTokenProvider');
  }
  return ctx;
}
