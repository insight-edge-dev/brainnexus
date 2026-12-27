/** The three kinds of a page or channel, in the words of the pages (Mission 45, TR01-01). A branded one needs no mark beside its name. */
export type PropertyKind = "branded" | "generic" | "adjacent";
export const KIND_MARK: Record<PropertyKind, string> = { branded: "", generic: "generic", adjacent: "neighbouring subject" };
export const withKind = (name: string, kind?: PropertyKind | null): string => (kind && KIND_MARK[kind] ? `${name} (${KIND_MARK[kind]})` : name);
