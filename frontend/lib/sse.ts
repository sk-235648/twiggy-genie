import type { ChatEvent } from "./api";

/** The backend sends a sign of life every 15 seconds, so a longer silence is a broken connection. */
export const SILENCE_MS = 45_000;

export class StreamBroken extends Error {}

/**
 * Read the events of an answer as they arrive.
 *
 * EventSource cannot send a message, so this reads the response of a normal request. It ends
 * without an error when the stream ends. Whether the answer is complete is shown only by its
 * last event, "done".
 */
export async function* readEvents(
  body: ReadableStream<Uint8Array>, silence = SILENCE_MS,
): AsyncGenerator<ChatEvent> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      const { done, value } = await withTimeout(reader.read(), silence);
      buffer += decoder.decode(value, { stream: !done });
      // Every event ends with an empty line. What follows it may be only a part of the next one.
      const parts = buffer.split(/\r?\n\r?\n/);
      buffer = parts.pop() ?? "";
      for (const part of parts) {
        const event = parse(part);
        if (event) yield event;
      }
      if (done) return;
    }
  } finally {
    // Also when the user presses stop or an error occurs. A finished stream ignores it.
    reader.cancel().catch(() => {});
  }
}

function parse(part: string): ChatEvent | null {
  const data = part
    .split(/\r?\n/)
    .filter((line) => line.startsWith("data:")) // lines starting with ":" only keep it open
    .map((line) => line.slice(5).replace(/^ /, ""))
    .join("\n");
  if (!data) return null;
  try {
    return JSON.parse(data) as ChatEvent;
  } catch {
    throw new StreamBroken("An event could not be read");
  }
}

function withTimeout<Value>(promise: Promise<Value>, ms: number): Promise<Value> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new StreamBroken("Nothing arrived for too long")), ms);
    promise.then(resolve, reject).finally(() => clearTimeout(timer));
  });
}
