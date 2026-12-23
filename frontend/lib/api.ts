import type {
  DeleteResearchResponse,
  HealthResponse,
  ProfileResponse,
  ResearchCreateResponse,
  ResearchEvent,
  ResearchHistoryResponse,
  ResearchJobStatus,
  ResearchResultResponse,
  ResearchSessionDetailResponse,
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
    // Fallback to HTTP status text.
  }
  return response.statusText || `Request failed with status ${response.status}`;
}

async function apiFetch<T>(
  path: string,
  accessToken?: string,
  init?: RequestInit
): Promise<T> {
  const url = `${getApiBaseUrl()}${path}`;
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(init?.headers as Record<string, string> | undefined),
  };
  if (accessToken) {
    headers.Authorization = `Bearer ${accessToken}`;
  }

  let response: Response;
  try {
    response = await fetch(url, {
      ...init,
      headers,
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
  return apiFetch<HealthResponse>("/api/health", undefined, { cache: "no-store" });
}

export async function fetchProfile(accessToken: string): Promise<ProfileResponse> {
  return apiFetch<ProfileResponse>("/api/profile", accessToken, {
    cache: "no-store",
  });
}

export async function updateProfile(
  accessToken: string,
  displayName: string
): Promise<ProfileResponse> {
  return apiFetch<ProfileResponse>("/api/profile", accessToken, {
    method: "PATCH",
    body: JSON.stringify({ display_name: displayName }),
  });
}

export async function startResearch(
  accessToken: string,
  topic: string
): Promise<ResearchCreateResponse> {
  return apiFetch<ResearchCreateResponse>("/api/research", accessToken, {
    method: "POST",
    body: JSON.stringify({ topic }),
  });
}

export async function fetchResearchHistory(
  accessToken: string,
  options?: {
    q?: string;
    status?: ResearchJobStatus | "";
    limit?: number;
    offset?: number;
  }
): Promise<ResearchHistoryResponse> {
  const params = new URLSearchParams();
  if (options?.q?.trim()) params.set("q", options.q.trim());
  if (options?.status) params.set("status", options.status);
  if (typeof options?.limit === "number") params.set("limit", String(options.limit));
  if (typeof options?.offset === "number") params.set("offset", String(options.offset));

  const query = params.toString();
  return apiFetch<ResearchHistoryResponse>(
    `/api/research${query ? `?${query}` : ""}`,
    accessToken,
    { cache: "no-store" }
  );
}

export async function fetchResearchDetail(
  accessToken: string,
  researchId: string
): Promise<ResearchSessionDetailResponse> {
  return apiFetch<ResearchSessionDetailResponse>(
    `/api/research/${encodeURIComponent(researchId)}`,
    accessToken,
    { cache: "no-store" }
  );
}

export async function fetchResearchStatus(
  accessToken: string,
  researchId: string
): Promise<ResearchStatusResponse> {
  return apiFetch<ResearchStatusResponse>(
    `/api/research/${encodeURIComponent(researchId)}/status`,
    accessToken,
    { cache: "no-store" }
  );
}

export async function fetchResearchResult(
  accessToken: string,
  researchId: string
): Promise<ResearchResultResponse> {
  return apiFetch<ResearchResultResponse>(
    `/api/research/${encodeURIComponent(researchId)}/result`,
    accessToken,
    { cache: "no-store" }
  );
}

export async function cancelResearch(
  accessToken: string,
  researchId: string
): Promise<ResearchStatusResponse> {
  return apiFetch<ResearchStatusResponse>(
    `/api/research/${encodeURIComponent(researchId)}/cancel`,
    accessToken,
    { method: "POST" }
  );
}

export async function retryResearch(
  accessToken: string,
  researchId: string
): Promise<ResearchCreateResponse> {
  return apiFetch<ResearchCreateResponse>(
    `/api/research/${encodeURIComponent(researchId)}/retry`,
    accessToken,
    { method: "POST" }
  );
}

export async function deleteResearchSession(
  accessToken: string,
  researchId: string
): Promise<DeleteResearchResponse> {
  return apiFetch<DeleteResearchResponse>(
    `/api/research/${encodeURIComponent(researchId)}`,
    accessToken,
    { method: "DELETE" }
  );
}

export interface StreamHandlers {
  getAccessToken: () => Promise<string | null>;
  lastEventId?: number;
  onOpen?: () => void;
  onEvent: (event: ResearchEvent) => void;
  onError?: (willRetry: boolean, message?: string) => void;
  onClose?: () => void;
}

function parseSseBlock(block: string): ResearchEvent | null {
  const lines = block.split("\n");
  const dataLines: string[] = [];

  for (const line of lines) {
    if (!line || line.startsWith(":")) {
      continue;
    }
    if (line.startsWith("data:")) {
      dataLines.push(line.slice(5).trimStart());
    }
  }

  if (dataLines.length === 0) {
    return null;
  }

  try {
    return JSON.parse(dataLines.join("\n")) as ResearchEvent;
  } catch {
    return null;
  }
}

/**
 * Connect to the authenticated SSE endpoint using fetch() + ReadableStream.
 * Passes the Supabase JWT via Authorization header (never in URL query strings)
 * and replays missed events on reconnect via Last-Event-ID.
 */
export function connectResearchStream(
  researchId: string,
  handlers: StreamHandlers
): () => void {
  const controller = new AbortController();
  let closedByCaller = false;
  let lastSeenId = handlers.lastEventId ?? 0;

  const runStream = async () => {
    const maxRetries = 4;
    let attempt = 0;

    while (!closedByCaller) {
      const token = await handlers.getAccessToken();
      if (!token) {
        handlers.onError?.(false, "Authentication session expired.");
        return;
      }

      const headers: Record<string, string> = {
        Authorization: `Bearer ${token}`,
        Accept: "text/event-stream",
      };
      if (lastSeenId > 0) {
        headers["Last-Event-ID"] = String(lastSeenId);
      }

      try {
        const response = await fetch(
          `${getApiBaseUrl()}/api/research/${encodeURIComponent(researchId)}/stream`,
          {
            method: "GET",
            headers,
            signal: controller.signal,
            cache: "no-store",
          }
        );

        if (!response.ok || !response.body) {
          const detail = await parseErrorDetail(response);
          const nonRetryable =
            response.status === 401 ||
            response.status === 403 ||
            response.status === 404;
          if (nonRetryable || attempt >= maxRetries) {
            handlers.onError?.(false, detail);
            return;
          }
          attempt += 1;
          handlers.onError?.(true, detail);
          await new Promise((r) => setTimeout(r, 1000 * attempt));
          continue;
        }

        attempt = 0;
        handlers.onOpen?.();

        const reader = response.body.getReader();
        const decoder = new TextDecoder("utf-8");
        let buffer = "";
        let sawTerminalEvent = false;

        while (!closedByCaller) {
          const { value, done } = await reader.read();
          if (done) break;

          buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
          let splitIndex = buffer.indexOf("\n\n");
          while (splitIndex !== -1) {
            const rawBlock = buffer.slice(0, splitIndex);
            buffer = buffer.slice(splitIndex + 2);
            const parsed = parseSseBlock(rawBlock);
            if (parsed) {
              if (typeof parsed.id === "number" && parsed.id > lastSeenId) {
                lastSeenId = parsed.id;
              }
              handlers.onEvent(parsed);
              if (
                parsed.event_type === "research_completed" ||
                parsed.event_type === "research_failed"
              ) {
                sawTerminalEvent = true;
              }
            }
            splitIndex = buffer.indexOf("\n\n");
          }

          if (sawTerminalEvent) {
            break;
          }
        }

        handlers.onClose?.();
        return;
      } catch (err) {
        if (closedByCaller || controller.signal.aborted) {
          return;
        }
        if (attempt >= maxRetries) {
          handlers.onError?.(
            false,
            err instanceof Error ? err.message : "SSE connection lost."
          );
          return;
        }
        attempt += 1;
        handlers.onError?.(true);
        await new Promise((r) => setTimeout(r, 1000 * attempt));
      }
    }
  };

  void runStream();

  return () => {
    closedByCaller = true;
    controller.abort();
  };
}
