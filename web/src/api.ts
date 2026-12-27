// Everything the page asks the Python API for.

export type JobSummary = {
  job_id: string;
  filename: string;
  submitted_by: string;
  created_at: string;
};

export type JobStatus =
  | "WAITING_FOR_FILE"
  | "VALIDATING"
  | "REJECTED"
  | "PROCESSING"
  | "FINISHED";

export type Row = {
  row_number: number;
  data: Record<string, string | number | null>;
  validation_status: "PASSED" | "FAILED";
  processing_status: "NOT_PROCESSED" | "IN_QUEUE" | "IN_PROGRESS" | "COMPLETED" | "FAILED";
  error_type: "" | "BUSINESS" | "SYSTEM";
  error_reason: string;
  attempts: number;
};

export type Job = JobSummary & {
  status: JobStatus;
  error: string;
  validation: { total: number; passed: number; failed: number };
  processing: {
    total: number;
    in_queue: number;
    in_progress: number;
    completed: number;
    failed: number;
  };
  rows: Row[];
};

export type HistoryEntry = { at: string; status: string; actor: string; details: string };

async function request<T>(token: string, path: string, body?: unknown): Promise<T> {
  const response = await fetch(`/api${path}`, {
    method: body ? "POST" : "GET",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!response.ok) {
    const problem = await response.json().catch(() => null);
    throw new Error(
      typeof problem?.detail === "string"
        ? problem.detail
        : `The API did not answer correctly (${response.status}). Is it running?`,
    );
  }
  return response.json();
}

export const listJobs = (token: string) => request<JobSummary[]>(token, "/jobs");

export const getJob = (token: string, jobId: string) => request<Job>(token, `/jobs/${jobId}`);

export const getHistory = (token: string, jobId: string, row: number) =>
  request<HistoryEntry[]>(token, `/jobs/${jobId}/rows/${row}/history`);

/** Creates a job, then sends the file straight to S3. Returns the job ID. */
export async function submitFile(token: string, file: File): Promise<string> {
  const { job_id, upload } = await request<{
    job_id: string;
    upload: { url: string; fields: Record<string, string> };
  }>(token, "/jobs", { filename: file.name });

  const form = new FormData();
  for (const [name, value] of Object.entries(upload.fields)) form.append(name, value);
  form.append("file", file); // S3 requires the file to be last

  const response = await fetch(upload.url, { method: "POST", body: form }).catch(() => {
    throw new Error("Could not reach S3. Check the bucket's CORS setting.");
  });
  if (!response.ok) throw new Error(`S3 refused the upload (${response.status}).`);
  return job_id;
}
