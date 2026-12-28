"use client";

/** Mission 44: an amount of credits as a person writes it ("0.05"). The backend counts in millionths of a credit; the
 * value given and returned here is that whole number as text ("50000"). What is no amount is passed on as typed, so that
 * the form's own check refuses it. */
import { useState, type InputHTMLAttributes } from "react";
import { creditsOf, microOf } from "../../lib/credits";

export function CreditsInput({ value, onChange, ...rest }: { value: string; onChange: (micro: string) => void } & Omit<InputHTMLAttributes<HTMLInputElement>, "value" | "onChange">) {
  const [typed, setTyped] = useState(() => creditsOf(value));
  const now = microOf(typed);
  // the form changed the value itself (reset, undo): show that; else keep the text as the person is typing it
  const text = value === now || (value === "" && !/^\d+$/.test(now)) ? typed : creditsOf(value);
  return (
    <input
      className="input"
      inputMode="decimal"
      {...rest}
      value={text}
      onChange={(e) => {
        setTyped(e.target.value);
        onChange(microOf(e.target.value));
      }}
    />
  );
}
