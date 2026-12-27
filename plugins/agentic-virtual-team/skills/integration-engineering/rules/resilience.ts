// Esempi delle regole TypeScript di resilience.yml: `ruleid` deve dare un rilievo, `ok` no.
import axios from "axios";

const signal = AbortSignal.timeout(5000);

export async function calls(url: string, body: string): Promise<void> {
  // ruleid: no-timeout-js-fetch
  await fetch(url);
  // ruleid: no-timeout-js-fetch
  await fetch(url, { method: "POST", body });
  // ok: no-timeout-js-fetch
  await fetch(url, { method: "POST", body, signal: AbortSignal.timeout(5000) });
  // ruleid: no-timeout-js-axios
  await axios.post(url, body);
  // ok: no-timeout-js-axios
  await axios.post(url, body, { timeout: 5000 });
  // ruleid: no-timeout-js-axios
  await axios(url);
  // ruleid: no-timeout-js-axios
  await axios({ url });
  // ok: no-timeout-js-axios
  await axios({ url, timeout: 5000 });
  // ruleid: no-timeout-js-axios
  axios.create({ baseURL: url });
  // ok: no-timeout-js-axios
  axios.create({ baseURL: url, timeout: 5000 });
}

export async function forever(send: () => Promise<string>, wait: (ms: number) => Promise<void>): Promise<string> {
  // ruleid: unbounded-retry-js-loop
  while (true) {
    try {
      return await send();
    } catch (error) {
      await wait(1000);
    }
  }
}

export async function bounded(send: () => Promise<string>, wait: (ms: number) => Promise<void>): Promise<string> {
  let attempt = 0;
  // ok: unbounded-retry-js-loop
  while (true) {
    try {
      return await send();
    } catch (error) {
      attempt += 1;
      if (attempt === 5) {
        throw error;
      }
      await wait(Math.random() * Math.min(30000, 1000 * 2 ** attempt));
    }
  }
}

export async function errors(url: string, send: () => Promise<void>, log: Console): Promise<unknown> {
  // ruleid: unhandled-error-js-catch
  try {
    await send();
  } catch (error) {
  }
  // ok: unhandled-error-js-catch
  try {
    await send();
  } catch (error) {
    log.warn("invio non riuscito", { code: error.code });
    throw error;
  }
  // ruleid: unhandled-error-js-status
  await (await fetch(url, { signal: signal })).json();
  const response = await fetch(url, { signal: signal });
  if (!response.ok) {
    throw new Error(`stato ${response.status}`);
  }
  // ok: unhandled-error-js-status
  return response.json();
}

export async function unchecked(url: string): Promise<unknown> {
  const response = await fetch(url, { signal: signal });
  // ruleid: unhandled-error-js-status
  return response.json();
}

export async function drain(queue: { next: () => Promise<string | null> }, log: Console): Promise<void> {
  // ok: unbounded-retry-js-loop
  while (true) {
    try {
      const item = await queue.next();
      if (item === null) {
        break;
      }
    } catch (error) {
      log.error("messaggio scartato", { code: error.code });
    }
  }
}
