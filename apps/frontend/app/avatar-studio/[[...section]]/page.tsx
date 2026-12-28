// Mission 44 (operator-approved, beyond RC4; sandbox, pre-T00): Avatar & Voice Studio for both dashboards.
import { notFound, redirect } from "next/navigation";
import { AvatarStudioView } from "../../../src/components/avatar-studio/StudioView";
import { getApiMode } from "../../../src/lib/mode";
import { SECTIONS } from "../../../src/lib/studio-client";
import "../../../src/components/avatar-studio/studio.css";

export const dynamic = "force-dynamic";

export default async function Page({ params }: { params: Promise<{ section?: string[] }> }) {
  const { section } = await params;
  if (!section?.length) redirect("/avatar-studio/presenters");
  const found = SECTIONS.find((s) => s.key === section[0]);
  if (!found || section.length > 1) notFound();
  return <AvatarStudioView mode={getApiMode()} section={found.key} />;
}
