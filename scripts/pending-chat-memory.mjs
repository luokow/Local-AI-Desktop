// One instance per Local AI stdio connection. Keep only completion signals,
// never private message text. Background episode enrichment can continue.
export class PendingChatMemory {
  #captures = new Set();
  #enrichment = Promise.resolve();

  // The desktop serializes remember calls. A published trace must unblock the
  // next capture even if MemOS is still summarizing the preceding episode.
  enrich(close) {
    this.#enrichment = this.#enrichment.then(close).catch(() => {
      console.error("Local AI: episode enrichment failed after trace capture");
    });
  }

  drain(timeoutMs = 4_000) {
    // MemosStdioClient waits five seconds before forcing process exit.
    return this.#within(this.#enrichment, timeoutMs);
  }

  begin() {
    const { promise, resolve } = Promise.withResolvers();
    this.#captures.add(promise);
    return () => {
      if (this.#captures.delete(promise)) resolve();
    };
  }

  async beforeSearch(timeoutMs = 120_000) {
    if (!this.#captures.size) return true;
    // Only writes already received when this query started can delay it.
    return this.#within(Promise.all([...this.#captures]), timeoutMs);
  }

  async #within(work, timeoutMs) {
    let timer;
    const deadline = new Promise(resolve => {
      timer = setTimeout(() => resolve(false), timeoutMs);
    });
    try {
      return await Promise.race([work.then(() => true), deadline]);
    } finally {
      clearTimeout(timer);
    }
  }
}
