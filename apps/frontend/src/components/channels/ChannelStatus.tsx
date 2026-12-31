import { postText } from "../../lib/channels-client";
import { explainError } from "../../lib/multiclient-client";
import { ActionStatus } from "../m37/common";
import { Notice } from "../ui/primitives";
import { SupportDetails } from "../ui/SupportDetails";

/** ``ActionStatus`` for a Telegram channel or a Facebook Page: where the shared hint speaks of YouTube or a video, the words of a post are used. */
export function ChannelStatus({ a, testId }: { a: { done: string | null; error: unknown }; testId: string }) {
  const e = a.error ? explainError(a.error) : null;
  const own = e ? postText(e.code) : null;
  if (!e || !own) return <ActionStatus a={a} testId={testId} />;
  return (
    <div role="alert" data-testid={`${testId}-error`} data-code={e.code}>
      <Notice tone="bad">
        <strong>{own}</strong> {e.message}
        <SupportDetails error={{ error_code: e.code, correlation_id: e.correlationId }} />
      </Notice>
    </div>
  );
}
