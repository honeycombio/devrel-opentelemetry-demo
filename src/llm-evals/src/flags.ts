const OFREP_URL = `http://${process.env.FLAGD_HOST ?? 'flagd'}:${process.env.FLAGD_OFREP_PORT ?? '8016'}/ofrep/v1/evaluate/flags`;

/** Evaluate a boolean flag through flagd's OFREP API, falling back when flagd is unreachable. */
export async function evaluateFlag(key: string, fallback: boolean): Promise<boolean> {
  try {
    const res = await fetch(`${OFREP_URL}/${key}`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: '{}',
      signal: AbortSignal.timeout(2000),
    });
    if (res.ok) {
      const body = (await res.json()) as { value?: unknown };
      if (typeof body.value === 'boolean') return body.value;
    }
  } catch {
    // flagd unreachable: use the fallback below
  }
  return fallback;
}
