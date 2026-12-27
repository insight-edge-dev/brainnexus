/** Mission 45: the look back 7 and 30 days after a confirmed publication (/sandbox/v1/analytics/look-back). */
import type { LookBackIn, LookBackView } from "../contracts/generated";
import { intentKey, registerErrorText } from "./multiclient-client";
import { sandboxGet, sandboxPost } from "./sandbox-client";

export const lookBackApi = {
  view: (brandId: string) => sandboxGet<LookBackView>(`analytics/look-back?${new URLSearchParams({ brand_id: brandId })}`),
  write: (body: LookBackIn) => sandboxPost<LookBackView>("analytics/look-back", body, intentKey("look-back")),
};

registerErrorText({
  TOO_EARLY: "These days are not over yet.",
  FIGURES_MISSING: "Fetch the figures first.",
  PROMISE_REFUSED: "A look back promises nothing.",
  CAPACITY_NOT_MEASURED: "Nobody knows yet whether more pieces can be made.",
  CAPACITY_FULL: "Work is waiting already. More pieces are not planned now.",
  NOT_COUNTED: "The days of this piece cannot be counted.",
});
