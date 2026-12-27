/** Mission 45 (T081): what a person compares after a backup was put back (/sandbox/v1/after-restore). Nothing is sent or ordered here. */
import type { RestoredDecisionIn, RestoredItem, RestoredList } from "../contracts/generated";
import { intentKey, registerErrorText, seg } from "./multiclient-client";
import { sandboxGet, sandboxPost } from "./sandbox-client";

registerErrorText({
  ALREADY_DECIDED: "Somebody has decided this already.",
  PLATFORM_REF_NOT_CONFIRMED: "The platform does not confirm this number for this channel. Check it once more.",
  RESTORE_CHECK_OPEN: "A backup was put back. A person first compares this with what really went out.",
  RESTORE_NOT_CHECKED: "This is a restored copy. The operator has to finish the restore first.",
});

export const afterRestoreApi = {
  get: () => sandboxGet<RestoredList>("after-restore"),
  decide: (id: string, b: RestoredDecisionIn) => sandboxPost<RestoredItem>(`after-restore/${seg(id)}/decide`, b, intentKey("after-restore")),
};
