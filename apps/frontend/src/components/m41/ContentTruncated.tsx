/** Mission 43: the backend searches an index of all content. While a large change is being added to it, it says so. */
export function ContentTruncated({ testId }: { testId: string }) {
  return (
    <div className="notice warn" role="status" data-testid={testId}>
      <strong>The list is being completed.</strong> Older content is still being added, so the totals and counts are too low. Load the page again in a moment.
    </div>
  );
}
