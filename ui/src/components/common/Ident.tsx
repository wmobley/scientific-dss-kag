import { useState } from 'react';

/**
 * An internal identifier (question, evidence, job id) shown small and copyable, out of the reading line (the visual
 * rules: ids are secondary).
 */
export function Ident({ value, label = 'id' }: { value: string; label?: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      className="dss-ident"
      title={`${label} ${value} (click to copy)`}
      onClick={() => {
        void navigator.clipboard?.writeText(value).then(() => {
          setCopied(true);
          window.setTimeout(() => setCopied(false), 1200);
        });
      }}
    >
      {copied ? 'copied' : value}
    </button>
  );
}
