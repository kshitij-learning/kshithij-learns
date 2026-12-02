"use client";

import { createContext, type ReactNode, useContext, useMemo, useState } from "react";

type Tutor = {
  isOpen: boolean;
  prefill: string;
  open: (prefill?: string) => void;
  close: () => void;
};

const Context = createContext<Tutor | null>(null);

/** Lets any student screen open the tutor, optionally with a suggested question. */
export function TutorProvider({ children }: { children: ReactNode }) {
  const [isOpen, setOpen] = useState(false);
  const [prefill, setPrefill] = useState("");
  const value = useMemo<Tutor>(
    () => ({
      isOpen,
      prefill,
      open: (text = "") => {
        setPrefill(text);
        setOpen(true);
      },
      close: () => setOpen(false),
    }),
    [isOpen, prefill],
  );
  return <Context.Provider value={value}>{children}</Context.Provider>;
}

export function useTutor(): Tutor {
  const value = useContext(Context);
  if (!value) throw new Error("useTutor outside TutorProvider");
  return value;
}
