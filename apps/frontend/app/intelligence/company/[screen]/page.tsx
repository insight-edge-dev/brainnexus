// Mission 48 (sandbox, pre-T00; PROPOSED ADR-0089, beyond RC4): one address for each screen of the company research.
import { notFound, redirect } from "next/navigation";
import { CompanyPage } from "../../../../src/components/m48/CompanyPages";
import { BASE, screenOf } from "../../../../src/lib/company-client";
import { getApiMode } from "../../../../src/lib/mode";

export const dynamic = "force-dynamic";

export default async function Page({ params }: { params: Promise<{ screen: string }> }) {
  const { screen } = await params;
  if (screen === "overview") redirect(BASE);
  if (!screenOf(screen)) notFound();
  return <CompanyPage mode={getApiMode()} screen={screen} />;
}
