/** Why more requests are open than pieces wait for an approval: some belong to a piece whose work stopped (Mission 46). */
export function StoppedNote({ n }: { n: number | null | undefined }) {
  if (!n) return null;
  return (
    <p className="small muted card-pad" style={{ margin: 0 }} data-testid="approvals-stopped">
      {n === 1 ? "1 of the pending ones belongs to a piece" : `${n} of the pending ones belong to pieces`} on which the work stopped. Such a piece does not count as waiting for an approval; open it to see why and what to do.
    </p>
  );
}
