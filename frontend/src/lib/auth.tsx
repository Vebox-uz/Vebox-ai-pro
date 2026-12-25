import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { getToken, githubExchange, login as apiLogin, me, register as apiRegister, setToken } from "./api";
import type { User } from "./api";

interface AuthState {
  user: User | null;
  loading: boolean;
  signIn: (email: string, password: string) => Promise<void>;
  signUp: (email: string, password: string, name: string) => Promise<void>;
  completeGithub: (code: string) => Promise<void>;
  signOut: () => void;
  /** Re-fetch /api/me (e.g. after profile changes elsewhere). */
  refresh: () => Promise<void>;
  /** Replace the cached user after a profile/avatar update. */
  setUser: (user: User) => void;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUserState] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let alive = true;
    if (!getToken()) {
      setLoading(false);
      return;
    }
    me()
      .then((u) => {
        if (alive) setUserState(u);
      })
      .catch(() => setToken(null))
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, []);

  const signIn = useCallback(async (email: string, password: string) => {
    const { token, user: u } = await apiLogin(email, password);
    setToken(token);
    setUserState(u);
  }, []);

  const signUp = useCallback(async (email: string, password: string, name: string) => {
    const { token, user: u } = await apiRegister(email, password, name);
    setToken(token);
    setUserState(u);
  }, []);

  const completeGithub = useCallback(async (code: string) => {
    const { token, user: u } = await githubExchange(code);
    setToken(token);
    setUserState(u);
  }, []);

  const signOut = useCallback(() => {
    setToken(null);
    setUserState(null);
  }, []);

  const refresh = useCallback(async () => {
    if (!getToken()) return;
    try {
      setUserState(await me());
    } catch {
      setToken(null);
      setUserState(null);
    }
  }, []);

  const setUser = useCallback((u: User) => setUserState(u), []);

  const value = useMemo(
    () => ({ user, loading, signIn, signUp, completeGithub, signOut, refresh, setUser }),
    [user, loading, signIn, signUp, completeGithub, signOut, refresh, setUser],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
