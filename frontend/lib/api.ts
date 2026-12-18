import type {
  HealthResponse,
  ResearchCreateResponse,
  ResearchEvent,
  ResearchResultResponse,
  ResearchStatusResponse,
} from "./types";

const DEFAULT_API_BASE_URL = "http://localhost:8000";

export function getApiBaseUrl(): string {
  const configured = process.env.NEXT_PUBLIC_API_BASE_URL?.trim();
  if (configured) {
    return configured.replace(/\/+$/, "");
  }
  return DEFAULT_API_BASE_URL;
}

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function parseErrorDetail(response: Response): Promise<string> {
  try {
    const data = (await response.json()) as {
      detail?: string | Array<{ msg?: string }>;
    };
    if (typeof data.detail === "string" && data.detail.trim()) {
      return data.detail;
    }
    if (Array.isArray(data.detail) && data.detail.length > 0) {
      return data.detail.map((d) => d.msg || "Invalid request").join("; ");
    }
  } catch {
    // Fallback to HTTP status text if body is not JSON.
  }
  return response.statusText || `Request failed with status ${response.status}`;
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${getApiBaseUrl()}${path}`;
  let response: Response;
  try {
    response = await fetch(url, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        ...(init?.headers ?? {}),
      },
    });
  } catch {
    throw new ApiError(
      `Unable to reach ResearchFlow API at ${getApiBaseUrl()}. Make sure the FastAPI server is running.`,
      0
    );
  }

  if (!response.ok) {
    const detail = await parseErrorDetail(response);
    throw new ApiError(detail, response.status);
  }

  return (await response.json()) as T;
}

export async function fetchHealth(): Promise<HealthResponse> {
  return apiFetch<HealthResponse>("/api/health", { cache: "no-store" });
}

export async function startResearch(topic: string): Promise<ResearchCreateResponse> {
  return apiFetch<ResearchCreateResponse>("/api/research", {
    method: "POST",
    body: JSON.stringify({ topic }),
  });
}

export async function fetchResearchStatus(
  researchId: string
): Promise<ResearchStatusResponse> {
  return apiFetch<ResearchStatusResponse>(
    `/api/research/${encodeURIComponent(researchId)}/status`,
    { cache: "no-store" }
  );
}

export async function fetchResearchResult(
  researchId: string
): Promise<ResearchResultResponse> {
  return apiFetch<ResearchResultResponse>(
    `/api/research/${encodeURIComponent(researchId)}/result`,
    { cache: "no-store" }
  );
}

export async function cancelResearch(
  researchId: string
): Promise<ResearchStatusResponse> {
  return apiFetch<ResearchStatusResponse>(
    `/api/research/${encodeURIComponent(researchId)}/cancel`,
    { method: "POST" }
  );
}

export interface StreamHandlers {
  lastEventId?: number;
  onOpen?: () => void;
  onEvent: (event: ResearchEvent) => void;
  onError?: (willRetry: boolean) => void;
}

const STREAM_EVENT_TYPES = [
  "research_started",
  "researcher_started",
  "researcher_completed",
  "writer_started",
  "writer_completed",
  "reviewer_started",
  "reviewer_completed",
  "revision_started",
  "research_completed",
  "research_failed",
] as const;

export function connectResearchStream(
  researchId: string,
  handlers: StreamHandlers
): () => void {
  let closedByCaller = false;
  let lastSeenId = handlers.lastEventId ?? 0;

  const query =
    lastSeenId > 0 ? `?last_event_id=${encodeURIComponent(lastSeenId)}` : "";
  const url = `${getApiBaseUrl()}/api/research/${encodeURIComponent(
    researchId
  )}/stream${query}`;

  const eventSource = new EventSource(url);

  eventSource.onopen = () => {
    handlers.onOpen?.();
  };

  const handleMessage = (rawEvent: MessageEvent<string>) => {
    if (closedByCaller) return;
    try {
      const parsed = JSON.parse(rawEvent.data) as ResearchEvent;
      if (typeof parsed.id === "number" && parsed.id > lastSeenId) {
        lastSeenId = parsed.id;
      }
      handlers.onEvent(parsed);

      if (
        parsed.event_type === "research_completed" ||
        parsed.event_type === "research_failed"
      ) {
        closedByCaller = true;
        eventSource.close();
      }
    } catch {
      // Ignore malformed SSE frames.
    }
  };

  for (const eventType of STREAM_EVENT_TYPES) {
    eventSource.addEventListener(
      eventType,
      handleMessage as EventListener
    );
  }

  eventSource.onerror = () => {
    if (closedByCaller) return;
    const willRetry = eventSource.readyState !== EventSource.CLOSED;
    handlers.onError?.(willRetry);
  };

  return () => {
    closedByCaller = true;
    eventSource.close();
  };
}
