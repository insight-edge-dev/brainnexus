import type { Metadata } from "next";
import { SignUpView } from "../../src/components/m45/commercial/SignUpView";
import { getApiMode } from "../../src/lib/mode";
import { OUTSIDE_PAGES } from "../../src/lib/nav";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: `${OUTSIDE_PAGES["/sign-up"]} · Brain Nexus` };

export default function Page() {
  return <SignUpView mode={getApiMode()} />;
}
