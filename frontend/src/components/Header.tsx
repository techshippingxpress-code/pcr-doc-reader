"use client";

import { useEffect, useState } from "react";
import { getHealth } from "@/lib/api";
import { LogoMark, GearIcon } from "./icons";

type Status = "checking" | "online" | "no-engine" | "offline";

const LABEL: Record<Status, string> = {
  checking: "Connecting…",
  online: "Local API online",
  "no-engine": "API up — no OCR engine",
  offline: "API offline",
};
const DOT: Record<Status, string> = {
  checking: "bg-muted",
  online: "bg-ok",
  "no-engine": "bg-flag",
  offline: "bg-flag",
};

interface HeaderProps {
  onSettingsClick: () => void;
}

export default function Header({ onSettingsClick }: HeaderProps) {
  const [status, setStatus] = useState<Status>("checking");
  const [detail, setDetail] = useState<string>("");

  useEffect(() => {
    getHealth()
      .then((h) => {
        setStatus(h.ocr_ready ? "online" : "no-engine");
        const engines = [
          h.rapidocr_installed ? "RapidOCR" : null,
          h.tesseract_path ? "Tesseract" : null,
          h.somark_configured ? "SoMark cloud" : null,
        ].filter(Boolean);
        const ollama = h.ollama.reachable
          ? `Ollama: ${h.ollama.models.map((m) => m.name).join(", ") || "no models"}`
          : "Ollama not reachable (LLM features off; OCR still works)";
        setDetail([`OCR engine: ${h.ocr_engine}`, ...engines, ollama].join(" · "));
      })
      .catch(() => {
        setStatus("offline");
        setDetail("Backend not reachable. Start it with .\\run.ps1 from the project root.");
      });
  }, []);

  return (
    <header className="sticky top-0 z-10 border-b border-rule bg-surface/90 backdrop-blur">
      <div className="mx-auto flex h-14 max-w-7xl items-center gap-3 px-5">
        <LogoMark className="h-7 w-7 text-accent" />
        <span className="text-[15px] font-semibold tracking-tight">Document Reader</span>
        <span
          className="ml-auto flex items-center gap-2 rounded-full border border-rule px-3 py-1 text-xs text-muted"
          role="status"
          title={detail || undefined}
        >
          <span className={`h-1.5 w-1.5 rounded-full ${DOT[status]}`} />
          {LABEL[status]}
        </span>
        <button
          onClick={onSettingsClick}
          className="p-1.5 rounded hover:bg-muted transition text-muted hover:text-foreground"
          aria-label="Settings"
        >
          <GearIcon className="h-5 w-5" />
        </button>
      </div>
    </header>
  );
}
