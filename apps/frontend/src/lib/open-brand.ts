/**
 * Mission 45: the brand that is open on the page, for requests whose address names none.
 *
 * A person may have different roles in different brands of a client. The backend judges every request by the brand it is
 * about: the address (or the record it names) decides, and only without one this header does. It is a statement of the page,
 * never a right: a brand that is not open to the person is refused, whatever the header says.
 */
const ID = /^[A-Za-z0-9_.:-]{1,128}$/;
const STORE = "bn_m37_scope"; // the choice made in the workspace's selector
let open: string | null = null;

export function setOpenBrand(brandId: string | null): void {
  open = brandId;
}

export function openBrandHeader(): Record<string, string> {
  let brand = open;
  if (!brand && typeof window !== "undefined") {
    try {
      const saved = JSON.parse(window.sessionStorage.getItem(STORE) ?? "null") as { brand_id?: unknown } | null;
      brand = typeof saved?.brand_id === "string" ? saved.brand_id : null;
    } catch {
      brand = null;
    }
  }
  return brand && ID.test(brand) ? { "x-bn-brand": brand } : {};
}
