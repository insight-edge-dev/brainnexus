/** Mission 42: the backend reads a bounded number of records per client and says when there are more. */
export function ContentTruncated({ testId }: { testId: string }) {
  return (
    <div className="notice warn" role="status" data-testid={testId}>
      <strong>Older content is not included.</strong> A client has more records than this view reads, so the totals and counts cover only the newest ones.
    </div>
  );
}
