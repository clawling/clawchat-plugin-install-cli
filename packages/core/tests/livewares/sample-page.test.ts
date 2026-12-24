import { describe, expect, it } from "vitest";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";

const APP_JS_PATH = path.resolve(__dirname, "../../../../livewares/openclaw/liveware-sample/app.js");
const APP_JS = fs.readFileSync(APP_JS_PATH, "utf8");

interface FakeResponse {
  status: number;
  ok: boolean;
  json(): Promise<unknown>;
}

function jsonResponse(status: number, body: unknown): FakeResponse {
  return {
    status,
    ok: status >= 200 && status < 300,
    async json() {
      return body;
    },
  };
}

function textResponse(status: number): FakeResponse {
  return {
    status,
    ok: status >= 200 && status < 300,
    async json() {
      throw new Error("not json");
    },
  };
}

interface FetchCall {
  url: string;
  cache?: RequestCache;
}

class FakeElement {
  hidden = false;
  disabled = false;
  textContent = "";
  value = "";
  placeholder = "";
  innerHTML = "";
  className = "";
  href = "";
  rel = "";
  type = "";
  srcdoc?: string;
  onclick: ((ev: { preventDefault(): void }) => void) | null = null;
  readonly attrs = new Map<string, string>();
  readonly children: FakeElement[] = [];
  readonly listeners = new Map<string, Array<() => void>>();

  setAttribute(name: string, value: string): void {
    this.attrs.set(name, value);
    if (name === "href") this.href = value;
  }

  getAttribute(name: string): string | null {
    return this.attrs.get(name) ?? null;
  }

  removeAttribute(name: string): void {
    this.attrs.delete(name);
    if (name === "srcdoc") delete this.srcdoc;
  }

  appendChild(child: FakeElement): FakeElement {
    this.children.push(child);
    return child;
  }

  addEventListener(event: string, fn: () => void): void {
    const list = this.listeners.get(event) ?? [];
    list.push(fn);
    this.listeners.set(event, list);
  }

  click(): void {
    for (const fn of this.listeners.get("click") ?? []) fn();
  }

  focus(): void {}
  remove(): void {}

  querySelector(_selector: string): FakeElement {
    return new FakeElement();
  }
}

class FakeEventSource {
  readonly listeners = new Map<string, Array<(ev: { data: string }) => void>>();

  constructor(public readonly url: string) {}

  addEventListener(type: string, fn: (ev: { data: string }) => void): void {
    const list = this.listeners.get(type) ?? [];
    list.push(fn);
    this.listeners.set(type, list);
  }

  emit(type: string, payload: unknown): void {
    const data = JSON.stringify(payload);
    for (const fn of this.listeners.get(type) ?? []) fn({ data });
  }
}

async function flushMicrotasks(): Promise<void> {
  for (let i = 0; i < 10; i++) {
    await new Promise<void>((resolve) => setImmediate(resolve));
  }
}

function mountSamplePage(
  handleFetch: (url: string, init?: RequestInit) => FakeResponse | Promise<FakeResponse>,
) {
  const elements = new Map<string, FakeElement>();
  const getEl = (id: string): FakeElement => {
    let el = elements.get(id);
    if (!el) {
      el = new FakeElement();
      elements.set(id, el);
    }
    return el;
  };
  const head = new FakeElement();
  const calls: FetchCall[] = [];
  let eventSource: FakeEventSource | null = null;

  const document = {
    title: "",
    head,
    documentElement: {
      lang: "",
      style: {
        setProperty(_key: string, _value: string) {},
      },
    },
    getElementById: getEl,
    querySelectorAll(_selector: string): FakeElement[] {
      return [];
    },
    querySelector(_selector: string): FakeElement | null {
      return null;
    },
    createElement(_tag: string): FakeElement {
      return new FakeElement();
    },
  };

  const sandbox: Record<string, unknown> = {
    document,
    location: { search: "?lang=en" },
    navigator: { language: "en" },
    setTimeout,
    clearTimeout,
    fetch(url: string, init?: RequestInit): Promise<FakeResponse> {
      calls.push({ url, cache: init?.cache });
      return Promise.resolve(handleFetch(url, init));
    },
    EventSource: class extends FakeEventSource {
      constructor(url: string) {
        super(url);
        eventSource = this;
      }
    },
  };
  sandbox.window = sandbox;

  vm.runInNewContext(APP_JS, sandbox, { filename: APP_JS_PATH });

  return {
    calls,
    el: getEl,
    get sse(): FakeEventSource {
      if (!eventSource) throw new Error("EventSource was not constructed");
      return eventSource;
    },
  };
}

describe("liveware-sample app.js", () => {
  it("loads tool HTML from /tool-content without requesting /tool.json", async () => {
    const page = mountSamplePage((url) => {
      if (url === "/state") {
        return jsonResponse(200, { stage: "tool", tool: "shopping-list", title: "List" });
      }
      if (url === "/tool-content") {
        return jsonResponse(200, { html: "<!doctype html><html><head></head><body>Fresh tool</body></html>" });
      }
      return textResponse(404);
    });

    await flushMicrotasks();

    const toolCalls = page.calls.filter((c) => c.url !== "/state");
    expect(toolCalls).toEqual([{ url: "/tool-content", cache: "no-store" }]);
    expect(page.calls.some((c) => c.url.startsWith("/tool.json"))).toBe(false);
    expect(page.el("tool-frame").srcdoc).toContain("<body>Fresh tool</body>");
    expect(page.el("tool-error").hidden).toBe(true);
  });

  it("falls back to /tool.json?v=<nonce> on 404, tries /tool-content again on reload, and uses distinct nonces", async () => {
    let legacyCount = 0;
    const page = mountSamplePage((url) => {
      if (url === "/state") {
        return jsonResponse(200, { stage: "tool", tool: "countdown" });
      }
      if (url === "/tool-content") {
        return textResponse(404);
      }
      if (url.startsWith("/tool.json?v=")) {
        legacyCount += 1;
        return jsonResponse(200, { html: `<!doctype html><html><head></head><body>Legacy ${legacyCount}</body></html>` });
      }
      return textResponse(404);
    });

    await flushMicrotasks();

    expect(page.el("tool-frame").srcdoc).toContain("<body>Legacy 1</body>");
    expect(page.el("tool-error").hidden).toBe(true);

    page.sse.emit("tool", {});
    await flushMicrotasks();

    const toolCalls = page.calls.filter((c) => c.url !== "/state");
    expect(toolCalls).toHaveLength(4);
    expect(toolCalls[0]).toEqual({ url: "/tool-content", cache: "no-store" });
    expect(toolCalls[2]).toEqual({ url: "/tool-content", cache: "no-store" });
    expect(toolCalls[1]?.cache).toBe("no-store");
    expect(toolCalls[3]?.cache).toBe("no-store");

    const firstUrl = new URL(toolCalls[1]!.url, "http://127.0.0.1");
    const secondUrl = new URL(toolCalls[3]!.url, "http://127.0.0.1");
    expect(firstUrl.pathname).toBe("/tool.json");
    expect(secondUrl.pathname).toBe("/tool.json");
    const firstV = firstUrl.searchParams.get("v");
    const secondV = secondUrl.searchParams.get("v");
    expect(firstV).toBeTruthy();
    expect(secondV).toBeTruthy();
    expect(secondV).not.toBe(firstV);
    expect(page.el("tool-frame").srcdoc).toContain("<body>Legacy 2</body>");
    expect(page.el("tool-error").hidden).toBe(true);
  });

  it("does not fall back and shows an error when /tool-content returns 500", async () => {
    const page = mountSamplePage((url) => {
      if (url === "/state") {
        return jsonResponse(200, { stage: "tool", tool: "habits" });
      }
      if (url === "/tool-content") {
        return jsonResponse(500, { error: "boom" });
      }
      return textResponse(404);
    });

    await flushMicrotasks();

    expect(page.calls.map((c) => c.url)).toEqual(["/state", "/tool-content"]);
    expect(page.el("tool-error").hidden).toBe(false);
    expect(page.el("tool-error-text").textContent).toContain("HTTP 500");
  });

  it("shows an error when both /tool-content and the /tool.json fallback return 404", async () => {
    const page = mountSamplePage((url) => {
      if (url === "/state") {
        return jsonResponse(200, { stage: "tool", tool: "habits" });
      }
      return textResponse(404);
    });

    await flushMicrotasks();

    const toolCalls = page.calls.filter((c) => c.url !== "/state");
    expect(toolCalls).toHaveLength(2);
    expect(toolCalls[0]?.url).toBe("/tool-content");
    expect(toolCalls[1]?.url.startsWith("/tool.json?v=")).toBe(true);
    expect(page.el("tool-error").hidden).toBe(false);
    expect(page.el("tool-error-text").textContent).toContain("HTTP 404");
  });

  it("skips the fallback request when a newer load supersedes a pending 404", async () => {
    let resolveFirst!: (res: FakeResponse) => void;
    let toolContentCount = 0;
    const page = mountSamplePage((url) => {
      if (url === "/state") {
        return jsonResponse(200, { stage: "tool", tool: "shopping-list" });
      }
      if (url === "/tool-content") {
        toolContentCount += 1;
        if (toolContentCount === 1) {
          return new Promise<FakeResponse>((resolve) => {
            resolveFirst = resolve;
          });
        }
        return jsonResponse(200, { html: "<!doctype html><html><head></head><body>Latest</body></html>" });
      }
      return textResponse(404);
    });

    await flushMicrotasks();
    page.sse.emit("tool", {});
    await flushMicrotasks();

    resolveFirst(textResponse(404));
    await flushMicrotasks();

    expect(page.calls.some((c) => c.url.startsWith("/tool.json"))).toBe(false);
    expect(page.el("tool-frame").srcdoc).toContain("<body>Latest</body>");
    expect(page.el("tool-error").hidden).toBe(true);
  });
});
