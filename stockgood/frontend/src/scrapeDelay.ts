// ============================================================
// FEATURE: ORDER_IMPORT
//
// [用途] 批量抓取间隔（HMV / BicCamera 更长），被申请页与抓取 Tab 共用
// [代码索引] docs/CODE_INDEX.md#feature-order_import
// ============================================================
const GENERAL_DELAY_MS = 350;
const HMV_OR_BIC_DELAY_MS = 1_500;
const FAILURE_EXTRA_DELAY_MS = 1_000;

function isRateLimitedRetailer(url: string): boolean {
  try {
    const host = new URL(url).hostname.toLowerCase();
    return (
      host === "hmv.co.jp" ||
      host.endsWith(".hmv.co.jp") ||
      host === "biccamera.com" ||
      host.endsWith(".biccamera.com")
    );
  } catch {
    return false;
  }
}

export function batchScrapeDelayMs(
  previousUrl: string,
  nextUrl: string,
  previousFailed: boolean,
): number {
  const retailerDelay =
    isRateLimitedRetailer(previousUrl) || isRateLimitedRetailer(nextUrl)
      ? HMV_OR_BIC_DELAY_MS
      : GENERAL_DELAY_MS;
  return retailerDelay + (previousFailed ? FAILURE_EXTRA_DELAY_MS : 0);
}

export function waitForBatchScrape(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/** 公开抓取有频率限制。后端说要等几秒（Retry-After）就等完再抓，最多等 5 次。 */
export async function retryWhenRateLimited<T>(
  scrape: () => Promise<T>,
  onWait: (seconds: number) => void,
  wait: (ms: number) => Promise<void> = waitForBatchScrape,
): Promise<T> {
  for (let waited = 0; ; waited += 1) {
    try {
      return await scrape();
    } catch (error) {
      const seconds = (error as { retryAfter?: number }).retryAfter ?? 0;
      if (!seconds || waited >= 5) throw error;
      onWait(seconds);
      await wait(seconds * 1000);
    }
  }
}
