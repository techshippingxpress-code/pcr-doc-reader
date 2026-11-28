"use client";

import { useEffect, useState } from "react";
import { getHealth } from "@/lib/api";
import { LogoMark } from "./icons";

type Status = "checking" | "online" | "no-key" | "offline";

const LABEL: Record<Status, string> = {
  checking: "Connecting…",
  online: "API online",
  "no-key": "OCR key missing",
  offline: "API offline",
};
const DOT: Record<Status, string> = {
  checking: "bg-muted",
  online: "bg-ok",
  "no-key": "bg-flag",
  offline: "bg-flag",
};

export default function Header() {
  const [status, setStatus] = useState<Status>("checking");

  useEffect(() => {
    getHealth()
      .then((h) => setStatus(h.ocr_configured ? "online" : "no-key"))
      .catch(() => setStatus("offline"));
  }, []);

  return (
    <header className="sticky top-0 z-10 border-b border-rule bg-surface/90 backdrop-blur">
      <div className="mx-auto flex h-14 max-w-7xl items-center gap-3 px-5">
        <LogoMark className="h-7 w-7 text-accent" />
        <span className="text-[15px] font-semibold tracking-tight">Document Reader</span>
        <span className="ml-auto flex items-center gap-2 rounded-full border border-rule px-3 py-1 text-xs text-muted" role="status">
          <span className={`h-1.5 w-1.5 rounded-full ${DOT[status]}`} />
          {LABEL[status]}
        </span>
      </div>
    </header>
  );
}
