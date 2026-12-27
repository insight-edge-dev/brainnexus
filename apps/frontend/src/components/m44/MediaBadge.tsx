import { hasNoFile, ORIGIN, releaseText, statusOf, type HasStatus } from "../../lib/media-status";

/**
 * What a file or a piece is and whether it may be published: the one badge of the product, on every card, player and list.
 * `corner` lays it over the picture. `long` adds the reason why it is not approved. The release is left out of a small
 * badge only while nothing was decided; an approval, a rehearsal and a development test are always named.
 */
export function MediaBadge({ of, long = false, corner = false, second = false }: { of: HasStatus; long?: boolean; corner?: boolean; /** beside a picture that carries the origin already: only what it does not say */ second?: boolean }) {
  if (hasNoFile(of))
    return second ? null : (
      <span className="media-badge" data-testid={corner ? "media-badge-corner" : "media-badge"} data-origin="NO_FILE" data-release="NOT_APPROVED">
        <span className="mb mb-open" title="No picture, video or sound file is stored for this piece.">NO FILE YET</span>
      </span>
    );
  const s = statusOf(of);
  const approved = s.release === "APPROVED_FOR_PUBLICATION";
  const release = approved || long || (!corner && (s.rehearsed || s.development_test));
  if (second && !release) return null;
  return (
    <span className={`media-badge${corner ? " media-badge-corner" : ""}`} data-testid={corner ? "media-badge-corner" : "media-badge"} data-origin={s.origin} data-release={s.release} data-rehearsed={s.rehearsed ? "true" : undefined}>
      {second ? null : (
        <span className={`mb mb-${s.origin.toLowerCase()}`} title={ORIGIN[s.origin].title}>
          {ORIGIN[s.origin].label}
        </span>
      )}
      {release ? (
        <span className={`mb ${approved ? "mb-approved" : "mb-open"}`} title={s.reason ?? undefined}>
          {approved ? <span aria-hidden="true">✓ </span> : null}
          {corner ? "APPROVED FOR PUBLICATION" : releaseText(s)}
        </span>
      ) : null}
      {long && s.reason && !approved ? <span className="small muted media-badge-why">{s.reason}</span> : null}
    </span>
  );
}
