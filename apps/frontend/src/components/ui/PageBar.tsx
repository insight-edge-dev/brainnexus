"use client";

/** Mission 45: what stands below the title of a page for every view of it, such as the choice of client and brand. */
import { createContext, useContext, type ReactNode } from "react";

const Bar = createContext<ReactNode>(null);
export const PageBarProvider = Bar.Provider;

export function PageBar() {
  return <>{useContext(Bar)}</>;
}
