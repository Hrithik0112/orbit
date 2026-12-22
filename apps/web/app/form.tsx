"use client";

import { useActionState, type ReactNode } from "react";
import { continueToWorkspace, type FormState } from "./actions";

export function ActionForm({ action, label, children, confirm }: {
  action: (state: FormState, form: FormData) => Promise<FormState>;
  label: string;
  children?: ReactNode;
  confirm?: string;
}) {
  const [state, submit, pending] = useActionState(action, {});
  return (<>{!state.key &&
    <form action={submit} onSubmit={event => {
      if (confirm && !window.confirm(confirm)) event.preventDefault();
    }}>
      <fieldset disabled={pending || Boolean(state.key)}>
        {children}
        <button type="submit">{pending ? "Working…" : label}</button>
      </fieldset>
      {state.error && <p className="error" role="alert">{state.error}</p>}
      {state.message && <p role="status">{state.message}</p>}
      {state.report && <div role="status">
        <p>{state.report.imported} imported · {state.report.duplicates} duplicates · {state.report.errors.length} invalid</p>
        {state.report.errors.length > 0 && <ul className="row-errors">
          {state.report.errors.map(error => <li key={error.row}>Line {error.row} — {error.message}</li>)}
        </ul>}
      </div>}
    </form>}
    {state.key && <div className="notice">
      <p>Save this access key before continuing. Orbit only shows it here.</p>
      <code className="access-key">{state.key}</code>
      <form action={continueToWorkspace}>
        <input type="hidden" name="access_key" value={state.key} />
        <button type="submit">Continue to workspace</button>
      </form>
    </div>}
  </>);
}
