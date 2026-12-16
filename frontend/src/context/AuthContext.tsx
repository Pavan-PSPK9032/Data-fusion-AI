import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { api, getStoredUser, getToken, setStoredUser, setToken } from "../lib/api";

interface AuthState {
  user: any | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<any>;
  register: (data: { email: string; password: string; full_name: string; organization?: string }) => Promise<any>;
  logout: () => void;
  refresh: () => Promise<void>;
  setUser: (user: any) => void;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUserState] = useState<any | null>(getStoredUser());
  const [loading, setLoading] = useState<boolean>(!!getToken());

  const setUser = useCallback((u: any) => {
    setUserState(u);
    setStoredUser(u);
  }, []);

  const logout = useCallback(() => {
    setToken(null);
    setStoredUser(null);
    setUserState(null);
  }, []);

  const refresh = useCallback(async () => {
    if (!getToken()) {
      setLoading(false);
      return;
    }
    try {
      const me = await api.me();
      setUser(me);
    } catch {
      logout();
    } finally {
      setLoading(false);
    }
  }, [logout, setUser]);

  useEffect(() => {
    refresh();
    const onUnauthorized = () => logout();
    window.addEventListener("datafusion:unauthorized", onUnauthorized);
    return () => window.removeEventListener("datafusion:unauthorized", onUnauthorized);
  }, [refresh, logout]);

  const login = useCallback(
    async (email: string, password: string) => {
      const res = await api.login({ email, password });
      setToken(res.access_token);
      setUser(res.user);
      return res.user;
    },
    [setUser],
  );

  const register = useCallback(
    async (data: { email: string; password: string; full_name: string; organization?: string }) => {
      const res = await api.register(data);
      setToken(res.access_token);
      setUser(res.user);
      return res.user;
    },
    [setUser],
  );

  const value = useMemo(() => ({ user, loading, login, register, logout, refresh, setUser }), [user, loading, login, register, logout, refresh, setUser]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
