import type { Ball } from "./types";

export const BALL_PAGE_SIZE = 250;

export async function replayPages(
  since: number,
  until: number,
  readPage: (since: number, until: number, limit: number) => Promise<Ball[]>,
  acceptPage: (balls: Ball[], cursor: number) => void,
  signal?: AbortSignal,
): Promise<void> {
  let cursor = since;
  while (cursor < until) {
    signal?.throwIfAborted();
    const page = await readPage(cursor, until, BALL_PAGE_SIZE);
    signal?.throwIfAborted();
    // Advance only after validating the entire page. A retry resumes at the
    // last accepted sequence, even after a dropped or invalid response.
    if (!page.length || page.length > BALL_PAGE_SIZE ||
        page.some((ball, index) => ball.seq !== cursor + index + 1 || ball.seq > until)) {
      throw new Error("Replay page is incomplete or out of order");
    }
    cursor = page[page.length - 1].seq;
    acceptPage(page, cursor);
  }
}
