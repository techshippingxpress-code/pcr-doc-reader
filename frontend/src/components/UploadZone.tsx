"use client";

import { useRef, useState } from "react";
import { UploadIcon } from "./icons";

type Props = Readonly<{
  onFile: (file: File, deep: boolean) => void;
  busy: boolean;
  variant?: "hero" | "compact";
}>;

const ACCEPT = "image/png,image/jpeg,image/webp,image/gif,image/bmp,image/tiff,application/pdf";

export default function UploadZone({ onFile, busy, variant = "compact" }: Props) {
  const input = useRef<HTMLInputElement>(null);
  const [drag, setDrag] = useState(false);
  const [deep, setDeep] = useState(false);
  const hero = variant === "hero";

  const hidden = (
    <input
      ref={input}
      type="file"
      accept={ACCEPT}
      className="hidden"
      onChange={(e) => {
        const f = e.target.files?.[0];
        if (f) onFile(f, deep);
        e.target.value = "";
      }}
    />
  );
  const dropProps = {
    onDragOver: (e: React.DragEvent) => {
      e.preventDefault();
      setDrag(true);
    },
    onDragLeave: () => setDrag(false),
    onDrop: (e: React.DragEvent) => {
      e.preventDefault();
      setDrag(false);
      const f = e.dataTransfer.files?.[0];
      if (f && !busy) onFile(f, deep);
    },
  };

  const deepToggle = (
    <label className="mt-2 flex cursor-pointer items-start gap-2 text-left text-xs text-muted">
      <input
        type="checkbox"
        checked={deep}
        onChange={(e) => setDeep(e.target.checked)}
        disabled={busy}
        className="mt-0.5"
      />
      <span>
        Deep layout analysis (vision AI — slower, better reading order &amp; tables on messy pages)
      </span>
    </label>
  );

  if (!hero) {
    return (
      <div {...dropProps} className={`rounded-lg border border-dashed p-3 ${drag ? "border-accent bg-accentsoft" : "border-rule bg-surface"}`}>
        {hidden}
        <button
          onClick={() => input.current?.click()}
          disabled={busy}
          className="flex w-full items-center justify-center gap-2 rounded-md bg-accent px-3 py-2 font-medium text-accentink shadow-card hover:opacity-90 disabled:opacity-50"
        >
          <UploadIcon className="h-4 w-4" />
          {busy ? "Reading…" : "Upload file"}
        </button>
        <p className="mt-2 text-center text-xs text-muted">or drop it here</p>
        {deepToggle}
      </div>
    );
  }

  return (
    <div
      {...dropProps}
      className={`rounded-2xl border-2 border-dashed px-6 py-12 text-center transition-colors ${
        drag ? "border-accent bg-accentsoft" : "border-rule bg-surface"
      } shadow-card`}
    >
      {hidden}
      <span className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-accentsoft text-accent">
        <UploadIcon className="h-6 w-6" />
      </span>
      <p className="mt-4 text-base font-medium">Drop a file here to get started</p>
      <p className="mt-1 text-sm text-muted">Scans, photos, screenshots, forms, reports, invoices</p>
      <button
        onClick={() => input.current?.click()}
        disabled={busy}
        className="mt-5 rounded-md bg-accent px-5 py-2.5 font-medium text-accentink shadow-card hover:opacity-90 disabled:opacity-50"
      >
        Choose a file
      </button>
      <p className="mt-4 text-xs text-muted">PNG · JPG · WEBP · TIFF · PDF — up to 10 MB</p>
      <div className="mx-auto mt-3 max-w-sm">{deepToggle}</div>
    </div>
  );
}


