import { useCallback, useEffect, useRef, useState } from "react";
import { useAuth } from "react-oidc-context";
import { getJob, listJobs, submitFile, type Job, type JobSummary } from "./api";
import JobDetails from "./JobDetails";

const REFRESH_MS = 3000;

export default function App() {
  const auth = useAuth();

  if (auth.isLoading) return <p className="center">Loading…</p>;

  if (!auth.isAuthenticated) {
    return (
      <main className="center">
        <h1>Dispute processing</h1>
        <p>Sign in to submit dispute files and follow their progress.</p>
        {auth.error && <p className="error" role="alert">{auth.error.message}</p>}
        <button className="primary" onClick={() => void auth.signinRedirect()}>Sign in</button>
      </main>
    );
  }

  const signOut = async () => {
    await auth.removeUser();
    const query = new URLSearchParams({
      client_id: import.meta.env.VITE_COGNITO_CLIENT_ID,
      logout_uri: window.location.origin,
    });
    window.location.href = `${import.meta.env.VITE_COGNITO_DOMAIN}/logout?${query}`;
  };

  // For a clear message only. The API makes the real check on every request.
  const groups = (auth.user!.profile["cognito:groups"] ?? []) as string[];
  const role = groups.join(", ") || "no role";

  return (
    <>
      <header>
        <strong>Dispute processing</strong>
        <span>{String(auth.user!.profile["cognito:username"] ?? "")} ({role})</span>
        <button onClick={() => void signOut()}>Sign out</button>
      </header>
      {groups.includes("Fraud_Analyst") ? (
        <Disputes token={auth.user!.access_token} />
      ) : (
        <main className="center">
          <h1>No access</h1>
          <p>You are signed in, but only the Fraud_Analyst role can submit and view disputes.</p>
        </main>
      )}
    </>
  );
}

function Disputes({ token }: { token: string }) {
  const [jobs, setJobs] = useState<JobSummary[]>([]);
  const [selectedId, setSelectedId] = useState<string>();
  const [job, setJob] = useState<Job>();
  const [file, setFile] = useState<File>();
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const fileInput = useRef<HTMLInputElement>(null);
  const wanted = useRef<string>(undefined);
  wanted.current = selectedId;

  const run = useCallback(async (action: () => Promise<void>) => {
    try {
      await action();
      setError("");
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : String(problem));
    }
  }, []);

  const refresh = useCallback(
    () =>
      run(async () => {
        setJobs(await listJobs(token));
        if (!selectedId) return;
        const latest = await getJob(token, selectedId);
        // Ignore the answer if another job was opened in the meantime.
        if (wanted.current === selectedId) setJob(latest);
      }),
    [run, token, selectedId],
  );

  useEffect(() => void refresh(), [refresh]);

  // Keep refreshing until the open job is finished.
  const working = !!job && job.status !== "FINISHED" && job.status !== "REJECTED";
  useEffect(() => {
    if (!working) return;
    const timer = setInterval(() => void refresh(), REFRESH_MS);
    return () => clearInterval(timer);
  }, [working, refresh]);

  const open = (jobId: string) => {
    if (jobId === selectedId) return;
    setJob(undefined);
    setSelectedId(jobId);
  };

  const submit = async () => {
    if (!file) return;
    setSubmitting(true);
    await run(async () => {
      open(await submitFile(token, file));
      setFile(undefined);
      fileInput.current!.value = "";
    });
    setSubmitting(false);
  };

  return (
    <main>
      <section className="submit">
        <label htmlFor="file">Dispute file (.xlsx)</label>
        <input
          id="file"
          ref={fileInput}
          type="file"
          accept=".xlsx"
          onChange={(event) => {
            const chosen = event.target.files?.[0];
            const valid = !chosen || chosen.name.toLowerCase().endsWith(".xlsx");
            setError(valid ? "" : "Only .xlsx files can be submitted.");
            setFile(valid ? chosen : undefined);
          }}
        />
        <button className="primary" disabled={!file || submitting} onClick={() => void submit()}>
          {submitting ? "Submitting…" : "Submit"}
        </button>
        <button onClick={() => void refresh()}>Refresh status</button>
      </section>

      {error && <p className="error" role="alert">{error}</p>}

      <div className="columns">
        <nav aria-label="Recent jobs">
          <h2>Recent jobs</h2>
          {jobs.length === 0 && <p className="muted">No files submitted yet.</p>}
          {jobs.map((item) => (
            <button
              key={item.job_id}
              className="job"
              aria-current={item.job_id === selectedId}
              onClick={() => open(item.job_id)}
            >
              <strong>{item.filename}</strong>
              <span>{new Date(item.created_at).toLocaleString()}</span>
              <span>{item.submitted_by}</span>
            </button>
          ))}
        </nav>
        {job ? (
          <JobDetails key={job.job_id} job={job} token={token} />
        ) : (
          <p className="muted">{selectedId ? "Loading…" : "Submit a file, or choose a job to see its status."}</p>
        )}
      </div>
    </main>
  );
}
