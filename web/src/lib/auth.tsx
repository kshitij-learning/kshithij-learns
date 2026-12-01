"use client";

import { type Auth, onIdTokenChanged, signOut as fbSignOut, type User } from "firebase/auth";
import {
  createContext,
  type ReactNode,
  useContext,
  useEffect,
  useMemo,
  useState,
  useSyncExternalStore,
} from "react";

import type { PublicConfig } from "@/lib/config";

export type AuthState = {
  config: PublicConfig;
  auth: Auth | null;
  status: "loading" | "signed-out" | "signed-in";
  user: User | null;
  token: () => Promise<string | null>;
  signOut: () => Promise<void>;
};

const Context = createContext<AuthState | null>(null);
const noSubscription = () => () => {};

export function AuthProvider({
  config,
  auth,
  children,
}: {
  config: PublicConfig;
  auth: Auth | null;
  children: ReactNode;
}) {
  const [user, setUser] = useState<User | null>(null);
  const [known, setKnown] = useState(false);
  // False on the server and in the first browser render, so both render "loading" alike.
  const hydrated = useSyncExternalStore(noSubscription, () => true, () => false);
  const ready = hydrated && (auth === null || known);

  useEffect(() => {
    if (!auth) return;
    return onIdTokenChanged(auth, (next) => {
      setUser(next);
      setKnown(true);
    });
  }, [auth]);

  const value = useMemo<AuthState>(
    () => ({
      config,
      auth,
      status: !ready ? "loading" : user ? "signed-in" : "signed-out",
      user,
      token: async () => (user ? user.getIdToken() : null),
      signOut: async () => {
        if (auth) await fbSignOut(auth);
      },
    }),
    [config, auth, ready, user],
  );
  return <Context.Provider value={value}>{children}</Context.Provider>;
}

export function useAuth(): AuthState {
  const value = useContext(Context);
  if (!value) throw new Error("useAuth outside AuthProvider");
  return value;
}
