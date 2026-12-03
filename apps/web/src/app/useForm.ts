import { useState, type FormEvent } from "react";
import { ApiError } from "./api";

/** Small form helper: values, per-field errors from the API, a top-level error, and a busy flag. */
export function useForm<T extends Record<string, unknown>>(initial: T) {
  const [values, setValues] = useState<T>(initial);
  const [errors, setErrors] = useState<Partial<Record<keyof T | string, string>>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const set = <K extends keyof T>(k: K, v: T[K]) => {
    setValues((s) => ({ ...s, [k]: v }));
    if (errors[k]) setErrors((e) => ({ ...e, [k]: undefined }));
  };

  const submit = (fn: (v: T) => Promise<void>, validate?: (v: T) => Partial<Record<keyof T, string>>) => async (e?: FormEvent) => {
    e?.preventDefault();
    if (busy) return;
    const local = validate?.(values) ?? {};
    const bad = Object.entries(local).filter(([, m]) => m);
    if (bad.length) {
      setErrors(local);
      setFormError(null);
      document.getElementById(`f-${bad[0][0]}`)?.focus();
      return;
    }
    setBusy(true);
    setFormError(null);
    setErrors({});
    try {
      await fn(values);
    } catch (err) {
      if (err instanceof ApiError) {
        setErrors(err.fields as Partial<Record<keyof T, string>>);
        const hasFields = Object.keys(err.fields).length > 0;
        if (!hasFields || err.code !== "validation_error") setFormError(err.message);
        const first = Object.keys(err.fields)[0];
        if (first) setTimeout(() => document.getElementById(`f-${first}`)?.focus());
      } else {
        setFormError("Something went wrong. Please try again.");
        console.error(err);
      }
    } finally {
      setBusy(false);
    }
  };

  return { values, set, errors, setErrors, formError, setFormError, busy, submit };
}
