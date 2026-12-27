import { Fragment, useEffect, useState } from "react";
import { getHistory, type HistoryEntry, type Job, type JobStatus, type Row } from "./api";

const JOB_LABELS: Record<JobStatus, string> = {
  WAITING_FOR_FILE: "Waiting for file",
  VALIDATING: "Validating",
  REJECTED: "Rejected",
  PROCESSING: "Processing",
  FINISHED: "Finished",
};

const ROW_LABELS: Record<string, string> = {
  PASSED: "Passed",
  NOT_PROCESSED: "Not processed",
  IN_QUEUE: "In queue",
  IN_PROGRESS: "In progress",
  COMPLETED: "Completed",
  FAILED: "Failed",
};

type Category = "FAILED_VALIDATION" | "FAILED_PROCESSING" | "IN_PROGRESS" | "COMPLETED";

/** Every transaction is in exactly one category, so the counts add up to the total. */
function categoryOf(row: Row): Category {
  if (row.validation_status === "FAILED") return "FAILED_VALIDATION";
  if (row.processing_status === "FAILED") return "FAILED_PROCESSING";
  if (row.processing_status === "COMPLETED") return "COMPLETED";
  return "IN_PROGRESS"; // waiting in the queue, or being processed
}

const LAST_COLUMNS = ["Acc Number", "Amount"];

function show(column: string, value: string | number | null) {
  if (value === null) return "(empty)";
  // Keep extra decimals visible, because they are a reason to fail validation.
  if (column === "Amount" && typeof value === "number")
    return value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 10 });
  return value;
}

export default function JobDetails({ job, token }: { job: Job; token: string }) {
  const [openRow, setOpenRow] = useState<number>();
  const [filter, setFilter] = useState<Category | "ALL">("ALL");
  const rows = job.rows.filter((row) => filter === "ALL" || categoryOf(row) === filter);
  const { validation, processing } = job;
  // The database does not keep the spreadsheet's column order, so put these last.
  const columns = Object.keys(job.rows[0]?.data ?? {}).sort(
    (a, b) => LAST_COLUMNS.indexOf(a) - LAST_COLUMNS.indexOf(b) || a.localeCompare(b),
  );
  const done = processing.completed + processing.failed;

  return (
    <article>
      <h2>
        {job.filename} <span className={`badge ${job.status}`}>{JOB_LABELS[job.status]}</span>
      </h2>
      <p className="muted">
        Job {job.job_id}, submitted by {job.submitted_by}
      </p>
      {job.error && <p className="error">{job.error}</p>}

      {job.rows.length > 0 && (
        <>
          <div className="counts" role="group" aria-label="Choose which transactions to show">
            {(
              [
                ["ALL", "Total Transactions", validation.total],
                ["FAILED_VALIDATION", "Failed Validation", validation.failed],
                ["FAILED_PROCESSING", "Failed Processing", processing.failed],
                ["IN_PROGRESS", "In Progress", processing.in_queue + processing.in_progress],
                ["COMPLETED", "Completed", processing.completed],
              ] as const
            ).map(([value, label, count]) => (
              <button
                key={value}
                aria-pressed={filter === value}
                onClick={() => setFilter(value)}
              >
                {label} <strong>{count}</strong>
              </button>
            ))}
          </div>
          <label className="progress">
            {done} of {processing.total} passed transactions processed
            <progress value={done} max={processing.total || 1} />
          </label>

          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>Row</th>
                  {columns.map((name) => <th key={name}>{name}</th>)}
                  <th>Validation</th>
                  <th>Processing</th>
                  <th>Error Type</th>
                  <th>Error Reason</th>
                  <th>History</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => {
                  const open = openRow === row.row_number;
                  return (
                    <Fragment key={row.row_number}>
                      <tr>
                        <td>{row.row_number}</td>
                        {columns.map((name) => <td key={name}>{show(name, row.data[name])}</td>)}
                        <td><Status value={row.validation_status} /></td>
                        <td><Status value={row.processing_status} /></td>
                        <td>{row.error_type && (row.error_type === "BUSINESS" ? "Business" : "System")}</td>
                        <td>{row.error_reason}</td>
                        <td>
                          <button
                            aria-expanded={open}
                            onClick={() => setOpenRow(open ? undefined : row.row_number)}
                          >
                            {open ? "Hide" : "Show"}
                          </button>
                        </td>
                      </tr>
                      {open && (
                        <tr className="history">
                          <td colSpan={columns.length + 6}>
                            <History jobId={job.job_id} row={row} token={token} />
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
            {rows.length === 0 && <p className="muted none">No transactions to show.</p>}
          </div>
        </>
      )}
    </article>
  );
}

function Status({ value }: { value: string }) {
  return <span className={`badge ${value}`}>{ROW_LABELS[value]}</span>;
}

function History({ jobId, row, token }: { jobId: string; row: Row; token: string }) {
  const [entries, setEntries] = useState<HistoryEntry[]>();
  const [error, setError] = useState("");

  useEffect(() => {
    getHistory(token, jobId, row.row_number)
      .then((loaded) => { setEntries(loaded); setError(""); })
      .catch((problem: Error) => setError(problem.message));
  }, [token, jobId, row.row_number, row.processing_status, row.attempts]);

  if (error) return <p className="error">{error}</p>;
  if (!entries) return <p>Loading…</p>;
  return (
    <ol>
      {entries.map((entry, index) => (
        <li key={index}>
          <time>{new Date(entry.at).toLocaleTimeString()}</time>
          <strong>{ROW_LABELS[entry.status] ?? entry.status}</strong>
          <span>by {entry.actor}</span>
          <span>{entry.details}</span>
        </li>
      ))}
    </ol>
  );
}
