import type { ReactNode } from "react";
import { Alert, Spinner } from "@/ui";
import type { ApiError } from "../api";

export function Page({ title, sub, action, children, narrow }: { title: ReactNode; sub?: ReactNode; action?: ReactNode; children: ReactNode; narrow?: boolean }) {
  return (
    <div className={`mx-auto w-full px-4 py-6 md:px-8 md:py-8 ${narrow ? "max-w-[880px]" : "max-w-[1200px]"}`}>
      <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div className="min-w-0">
          <h1 className="text-xl font-bold tracking-tight md:text-[24px] md:leading-8">{title}</h1>
          {sub && <p className="mt-1 text-base text-ink-3">{sub}</p>}
        </div>
        {action}
      </div>
      {children}
    </div>
  );
}

export function Loading({ error }: { error?: ApiError | null }) {
  if (error) return <Alert title="Couldn't load this page">{error.message}</Alert>;
  return (
    <div className="grid min-h-[40vh] place-items-center text-brand" role="status" aria-label="Loading">
      <Spinner size={28} />
    </div>
  );
}

export function Panel({ title, sub, children, footer, className }: { title?: ReactNode; sub?: ReactNode; children: ReactNode; footer?: ReactNode; className?: string }) {
  return (
    <section className={`min-w-0 rounded-xl border bg-surface ${className ?? ""}`}>
      {title && (
        <header className="border-b px-5 py-4 md:px-6">
          <h2 className="text-[15px] font-semibold leading-6">{title}</h2>
          {sub && <p className="mt-0.5 text-sm text-ink-3">{sub}</p>}
        </header>
      )}
      <div className="px-5 py-5 md:px-6">{children}</div>
      {footer && <footer className="flex flex-wrap items-center justify-end gap-3 border-t bg-surface-2 px-5 py-3 md:px-6 rounded-b-xl">{footer}</footer>}
    </section>
  );
}
