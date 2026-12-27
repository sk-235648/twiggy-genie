import { describe, expect, it } from "vitest";

import { readEvents, StreamBroken } from "@/lib/sse";

function stream(chunks: (string | Uint8Array)[], end = true): ReadableStream<Uint8Array> {
  return new ReadableStream({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(typeof chunk === "string" ? new TextEncoder().encode(chunk) : chunk);
      }
      if (end) controller.close();
    },
  });
}

async function all(body: ReadableStream<Uint8Array>, silence?: number) {
  const events = [];
  for await (const event of readEvents(body, silence)) events.push(event);
  return events;
}

const text = (delta: string) => ({ type: "text", delta });
const line = (event: object) => `data: ${JSON.stringify(event)}\n\n`;

describe("readEvents", () => {
  it("reads the same events wherever the network splits them, also inside ₹", async () => {
    const bytes = new TextEncoder().encode(line(text("₹272, ठीक है")) + ": ping\n\n" + line(text("b")));
    for (let at = 1; at < bytes.length; at++) {
      expect(await all(stream([bytes.slice(0, at), bytes.slice(at)]))).toEqual([
        text("₹272, ठीक है"), text("b"),
      ]);
    }
  });

  it("ignores signs of life and accepts Windows line ends", async () => {
    expect(await all(stream([": ping\n\n", "data: {\"type\":\"text\",\"delta\":\"a\"}\r\n\r\n"]))).toEqual([
      text("a"),
    ]);
  });

  it("drops an event that was cut off, and does not invent an end", async () => {
    const events = await all(stream([line(text("a")), 'data: {"type":"do']));
    expect(events).toEqual([text("a")]);
  });

  it("gives up after a long silence", async () => {
    await expect(all(stream([line(text("a"))], false), 20)).rejects.toThrow(StreamBroken);
  });

  it("refuses something that is not an event", async () => {
    await expect(all(stream(["data: <html>\n\n"]))).rejects.toThrow(StreamBroken);
  });
});
