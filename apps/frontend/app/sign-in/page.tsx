import type { Metadata } from "next";
import { SignInView } from "../../src/components/views/SignInView";
import { getApiMode } from "../../src/lib/mode";
import { OUTSIDE_PAGES } from "../../src/lib/nav";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: `${OUTSIDE_PAGES["/sign-in"]} · Brain Nexus` };

export default function SignInPage() {
  return <SignInView mode={getApiMode()} operator={process.env.BN_PLATFORM_OPERATOR_TENANT || "platform-operator"} />;
}
