"use client";

import { useEffect, useState } from "react";

type RejectionLog = {
  address: string;
  stage: string;
  field: string;
  actual: string;
  rule: string;
  reason: string;
};

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export function RejectedList({ runId }: { runId: string }) {
  const [logs, setLogs] = useState<RejectionLog[]>([]);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    fetch(`${API_URL}/analyze/${runId}/rejections`)
      .then((r) => r.json())
      .then((data) => setLogs(data.logs || []))
      .catch(() => setLogs([]));
  }, [runId]);

  if (logs.length === 0) return null;

  return (
    <div className="mt-6">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="text-sm font-medium text-[var(--muted)] hover:text-[var(--foreground)] transition-colors"
      >
        {open ? "▾" : "▸"} 제외된 후보 {logs.length}건 보기
      </button>
      {open && (
        <ul className="mt-3 space-y-2">
          {logs.map((log, i) => (
            <li
              key={i}
              className="rounded-lg border border-[var(--border)] bg-[var(--background)] px-4 py-2.5 text-xs text-[var(--muted)]"
            >
              <span className="font-medium text-[var(--foreground)]">{log.address}</span>
              {" — "}
              {log.reason}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
