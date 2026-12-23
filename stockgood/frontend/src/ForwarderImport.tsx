// ============================================================
// FEATURE: FORWARDER IMPORT（回单导入）
// 上传转运公司的发货表 → 按条码+件数对上分包草稿里的小包 → 按主单号建出库批次并移出草稿
// [后端] POST /api/forwarder-import/preview  POST /api/forwarder-import/apply
// 表里的客户姓名、电话、地址不会被读取或保存。
// ============================================================
import { useRef, useState } from "react";
import { getStaffHeaders } from "./api";

type Parcel = {
  sys: string;
  exp: string;
  main: string;
  route: string;
  pieces: number;
  box_no: number | null;
};
type Preview = { draft_rev: number; parcels: Parcel[]; matched: number; unmatched_boxes: number[] };

async function post<T>(path: string, file: File): Promise<T> {
  const form = new FormData();
  form.append("file", file);
  const res = await fetch(path, { method: "POST", body: form, credentials: "include", headers: getStaffHeaders() });
  const text = await res.text();
  if (!res.ok) {
    let detail = text || res.statusText;
    try {
      const body = JSON.parse(text);
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* plain text */
    }
    throw new Error(detail);
  }
  return JSON.parse(text) as T;
}

export default function ForwarderImport({ onApplied }: { onApplied: (summary: string) => void }) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [plan, setPlan] = useState<Preview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function choose(next: File) {
    setFile(next);
    setPlan(null);
    setError("");
    setBusy(true);
    try {
      // 等草稿最后一次自动保存落库，再预览
      await new Promise((resolve) => window.setTimeout(resolve, 800));
      setPlan(await post<Preview>("/api/forwarder-import/preview", next));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function apply() {
    if (!file || !plan || busy) return;
    if (!window.confirm(`把对上的 ${plan.matched} 个小包标记为已发出，并按主单号建出库批次？`)) return;
    setBusy(true);
    setError("");
    try {
      const result = await post<{ batches: { batch_id: number; main: string; boxes: number }[]; shipped_boxes: number[]; unmatched_parcels: string[] }>(
        `/api/forwarder-import/apply?draft_rev=${plan.draft_rev}`,
        file,
      );
      const batches = result.batches.map((b) => `#${b.batch_id}（主单号 ${b.main}，${b.boxes} 包）`).join("、");
      onApplied(
        `回单导入完成：小包 ${result.shipped_boxes.join("、")} 已标记发出，出库批次 ${batches}` +
          (result.unmatched_parcels.length ? `；${result.unmatched_parcels.length} 个包裹没对上，未处理` : ""),
      );
      setPlan(null);
      setFile(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="forwarder-import">
      <input
        ref={inputRef}
        type="file"
        hidden
        accept=".xlsx,.csv"
        onChange={(e) => {
          const next = e.currentTarget.files?.[0];
          e.currentTarget.value = "";
          if (next) void choose(next);
        }}
      />
      <button type="button" className="btn" disabled={busy} onClick={() => inputRef.current?.click()}>
        回单导入
      </button>
      {(plan || error || busy) && (
        <div className="forwarder-panel">
          {busy && <p className="muted">处理中…</p>}
          {error && <p className="arrival-error">{error}</p>}
          {plan && (
            <>
              <p>
                {file?.name}：{plan.parcels.length} 个包裹，对上 <strong>{plan.matched}</strong> 个小包
                {plan.parcels.length - plan.matched > 0 && (
                  <span className="arrival-error">，{plan.parcels.length - plan.matched} 个没对上</span>
                )}
                {plan.unmatched_boxes.length > 0 && (
                  <span className="muted">；草稿里还剩小包 {plan.unmatched_boxes.join("、")}</span>
                )}
              </p>
              <table className="arrival-table">
                <thead>
                  <tr>
                    <th>系统单号</th>
                    <th>快递单号</th>
                    <th>主单号</th>
                    <th>件数</th>
                    <th>对上的小包</th>
                  </tr>
                </thead>
                <tbody>
                  {plan.parcels.map((p) => (
                    <tr key={p.sys} className={p.box_no ? "is-ok" : "is-over"}>
                      <td>{p.sys}</td>
                      <td>{p.exp || "—"}</td>
                      <td>{p.main || "—"}</td>
                      <td>{p.pieces}</td>
                      <td>{p.box_no ? `小包 ${p.box_no}` : "没对上（条码或件数不一致）"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div className="toolbar">
                <button type="button" className="btn primary" disabled={busy || !plan.matched} onClick={apply}>
                  标记 {plan.matched} 个小包已发出
                </button>
                <button type="button" className="btn" disabled={busy} onClick={() => { setPlan(null); setFile(null); }}>
                  取消
                </button>
              </div>
            </>
          )}
        </div>
      )}
    </div>
  );
}
