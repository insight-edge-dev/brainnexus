import { useId } from "react";
import { BACKGROUNDS, type Background } from "../../lib/storyboard";

/** What stands behind the presenter and the words of one piece. "Automatic" leaves it to the system, scene by scene. */
export function BackgroundField({ value, onChange, disabled = false, testId }: { value: Background; onChange: (v: Background) => void; disabled?: boolean; testId: string }) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id}>Background style</label>
      <select id={id} className="select" value={value} disabled={disabled} onChange={(e) => onChange(e.target.value as Background)} data-testid={testId}>
        {BACKGROUNDS.map(([v, t]) => (
          <option key={v} value={v}>
            {t}
          </option>
        ))}
      </select>
    </div>
  );
}
