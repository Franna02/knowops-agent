import { useEffect, useState, type ChangeEvent } from "react";
import { api } from "./api";
import type { Attachment } from "./types";
import { ErrorBox, Icon, useLoad } from "./ui";

export const size = (bytes: number) =>
  bytes >= 1024 * 1024
    ? (bytes / 1024 / 1024).toFixed(1) + " MB"
    : Math.ceil(bytes / 1024) + " KB";
async function saveDownload(path: string, filename: string) {
  const blob = await api<Blob>(path, "GET", undefined, "blob");
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
export function UploadAttachments({
  ids,
  onChange,
  disabled,
  busy,
  setBusy,
  onValidityChange,
}: {
  onValidityChange: (valid: boolean) => void;
  ids: string[];
  onChange: (ids: string[]) => void;
  disabled: boolean;
  busy: boolean;
  setBusy: (value: boolean) => void;
}) {
  const restored = useLoad(
    () => Promise.all(ids.map((id) => api<Attachment>("/uploads/" + id))),
    [JSON.stringify(ids)],
  );
  const [error, setError] = useState<unknown>(null),
    [uploading, setUploading] = useState(false),
    [failed, setFailed] = useState<File[]>([]),
    [metadata, setMetadata] = useState<Attachment[]>([]);
  useEffect(() => {
    if (restored.data) setMetadata(restored.data);
  }, [restored.data]);
  useEffect(
    () => onValidityChange(failed.length === 0),
    [failed.length, onValidityChange],
  );
  async function upload(files: File[]) {
    setError(null);
    const failures: File[] = [];
    if (ids.length + files.length > 3) {
      setError(new Error("每张工单最多 3 个附件，请减少选择后重试。"));
      return;
    }
    setBusy(true);
    setUploading(true);
    const next = [...ids];
    try {
      for (const file of files) {
        try {
          if (
            file.size === 0 ||
            file.size > 5 * 1024 * 1024 ||
            !/^image\/(png|jpeg)$/.test(file.type)
          )
            throw new Error(file.name + "：请选择不超过 5 MB 的 PNG/JPG 图片");
          const result = await api<Attachment>(
            "/uploads?filename=" + encodeURIComponent(file.name),
            "POST",
            file,
          );
          next.push(result.id);
          setMetadata((rows) => [...rows, result]);
        } catch (error) {
          failures.push(file);
          setError(error);
        }
      }
      onChange(next);
      setFailed(failures);
    } finally {
      setUploading(false);
      setBusy(false);
    }
  }
  function choose(e: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(e.target.files || []);
    e.target.value = "";
    if (files.length) void upload(files);
  }
  return (
    <section className="upload-box">
      <label htmlFor="attachments">
        问题截图 <span className="muted">可选，最多 3 张，每张不超过 5 MB</span>
      </label>
      <input
        id="attachments"
        type="file"
        accept="image/png,image/jpeg,.png,.jpg,.jpeg"
        multiple
        disabled={disabled || busy || ids.length >= 3}
        onChange={choose}
      />
      <ErrorBox error={error || restored.error} />
      {ids.map((id) => {
        const file = metadata.find((file) => file.id === id);
        return (
          <div className="file-row" key={id}>
            <span>
              <Icon name="tickets" size={16} />
              {file?.filename || "已上传图片"}
              <small>{file ? size(file.size_bytes) : ""}</small>
            </span>
            <button
              className="text-button"
              type="button"
              disabled={disabled || busy}
              onClick={() => {
                onChange(ids.filter((value) => value !== id));
                setError(null);
              }}
            >
              移除
            </button>
          </div>
        );
      })}
      {failed.length > 0 && (
        <div className="error">
          {failed.length} 张图片上传失败。请重试或放弃失败图片后再提交。
          <span>{failed.map((file) => file.name).join("、")}</span>
          <button
            type="button"
            className="text-button"
            disabled={busy || disabled}
            onClick={() => void upload(failed)}
          >
            重试
          </button>
          <button
            type="button"
            className="text-button"
            disabled={busy || disabled}
            onClick={() => {
              setFailed([]);
              setError(null);
              onChange([...ids]);
            }}
          >
            放弃失败图片
          </button>
        </div>
      )}
      {uploading && (
        <p className="field-hint" role="status">
          正在上传并检查图片内容…
        </p>
      )}
    </section>
  );
}
export function TicketAttachments({ ticketId }: { ticketId: string }) {
  const data = useLoad(
    () => api<Attachment[]>(`/tickets/${ticketId}/attachments`),
    [ticketId],
  );
  const [busy, setBusy] = useState(false),
    [error, setError] = useState<unknown>(null);
  return (
    <section className="attachment-section">
      <strong>问题附件</strong>
      <ErrorBox error={error || data.error} retry={data.reload} />
      {data.loading ? (
        <p className="muted">正在读取附件…</p>
      ) : !data.data?.length ? (
        <p className="muted">本工单没有附件</p>
      ) : (
        data.data.map((file) => (
          <div className="file-row" key={file.id}>
            <span>
              <Icon name="tickets" size={17} />
              {file.filename}
              <small>{size(file.size_bytes)}</small>
            </span>
            <button
              type="button"
              className="text-button"
              disabled={busy}
              onClick={() => {
                setBusy(true);
                setError(null);
                void saveDownload(
                  `/tickets/${ticketId}/attachments/${file.id}/content`,
                  file.filename,
                )
                  .catch(setError)
                  .finally(() => setBusy(false));
              }}
            >
              下载
            </button>
          </div>
        ))
      )}
    </section>
  );
}
