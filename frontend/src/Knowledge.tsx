import { useState, type FormEvent } from "react";
import { api } from "./api";
import type { Context } from "./types";
import {
  ErrorBox,
  Empty,
  Icon,
  Loading,
  Modal,
  date,
  errorOf,
  useLoad,
} from "./ui";
import { size } from "./Attachments";
import { length, validLength, uploadWasDefinitelyRejected } from "./policy";
import { KnowledgeSearch } from "./KnowledgeSearch";

type GrantedRole = "employee" | "handler";
interface Base {
  id: string;
  name: string;
  slug: string;
  version: number;
  granted_roles: GrantedRole[];
  document_count: number;
}
interface Version {
  id: string;
  version_number: number;
  status: "queued" | "processing" | "ready" | "failed";
  filename: string;
  media_type: string;
  size_bytes: number;
  created_at: string;
  error_code: string | null;
  chunk_count: number;
}
interface Doc {
  id: string;
  title: string;
  version: number;
  is_removed: boolean;
  current_version_id: string | null;
  current_version: Version | null;
  latest_version: Version | null;
  created_at: string;
}
interface UploadResult {
  document: Doc;
  uploaded_version: Version;
}
type BusyProps = { busy: boolean; setBusy: (busy: boolean) => void };
const roleLabels = { employee: "员工", handler: "处理人员" };
const statusLabels = {
  queued: "待解析",
  processing: "处理中",
  ready: "可用",
  failed: "处理失败",
};
const processingErrors: Record<string, string> = {
  NO_EXTRACTABLE_TEXT: "未提取到文本；扫描版 PDF 需要先做 OCR。",
  DOCUMENT_TOO_LARGE:
    "文本超过 10 万字、500 页或 1000 个片段的处理上限，请拆分上传。",
  SOURCE_MISSING: "原文件丢失，请联系管理员检查存储。",
  SOURCE_INTEGRITY_ERROR: "原文件完整性检查失败，请重新上传。",
  DOCUMENT_UNAVAILABLE: "文档已移除或组织已停用。",
  PROCESSING_FAILED: "解析或向量化失败，请检查文件和处理进程后重试。",
};
function DocStatus({ doc }: { doc: Doc }) {
  const status = doc.latest_version?.status;
  return (
    <span
      className={
        "badge " +
        (doc.is_removed
          ? "closed"
          : status === "ready"
            ? "resolved"
            : status === "processing"
              ? "in_progress"
              : "pending")
      }
    >
      {doc.is_removed ? "已移除" : status ? statusLabels[status] : "待处理"}
    </span>
  );
}
function AccessLabels({ roles }: { roles: GrantedRole[] }) {
  return (
    <div className="access-labels">
      <span>管理员</span>
      {roles.map((role) => (
        <span key={role}>{roleLabels[role]}</span>
      ))}
    </div>
  );
}

export function KnowledgeList({
  context,
  busy,
  setBusy,
}: { context: Context } & BusyProps) {
  const admin = context.roles.includes("admin");
  const [q, setQ] = useState(""),
    [search, setSearch] = useState(""),
    [offset, setOffset] = useState(0),
    [create, setCreate] = useState(false);
  const data = useLoad(
    () =>
      api<Base[]>(
        `/knowledge-bases?limit=21&offset=${offset}&q=${encodeURIComponent(q)}`,
      ),
    [q, offset],
  );
  return (
    <>
      <div className="page-heading knowledge-heading">
        <div>
          <span className="eyebrow">KNOWLEDGE / 企业资料</span>
          <h1>知识库</h1>
          <p>
            {admin
              ? "管理企业资料和访问范围，让知识有序沉淀。"
              : "浏览当前组织向你开放的知识库与可用文档。"}
          </p>
        </div>
        {admin && (
          <button
            className="primary"
            disabled={busy}
            onClick={() => setCreate(true)}
          >
            <Icon name="plus" />
            创建知识库
          </button>
        )}
      </div>
      <form
        className="knowledge-search search"
        onSubmit={(e) => {
          e.preventDefault();
          setQ(search.trim());
          setOffset(0);
        }}
      >
        <Icon name="search" />
        <input
          aria-label="搜索知识库"
          placeholder="搜索知识库名称…"
          maxLength={120}
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <button type="submit" aria-label="执行知识库搜索">
          <Icon name="chevron" />
        </button>
      </form>
      <ErrorBox error={data.error} retry={data.reload} />
      {data.loading ? (
        <Loading />
      ) : !data.data?.length ? (
        <section className="panel">
          <Empty
            title={
              q
                ? "没有匹配的知识库"
                : admin
                  ? "还没有知识库"
                  : "暂无可访问的知识库"
            }
          >
            <p className="muted">
              {q
                ? "调整关键词后再试试。"
                : admin
                  ? "创建一个知识库，开始整理企业资料。"
                  : "请联系管理员授权。你仍可通过工单提交问题。"}
            </p>
          </Empty>
        </section>
      ) : (
        <div className="knowledge-grid">
          {data.data.slice(0, 20).map((base) => (
            <a
              className="panel knowledge-card"
              key={base.id}
              href={"#/knowledge/" + base.id}
            >
              <span className="knowledge-icon">
                <Icon name="tickets" size={25} />
              </span>
              <h2>{base.name}</h2>
              <p>
                {base.document_count} 份{admin ? "文档" : "可用文档"}
              </p>
              <div>
                <AccessLabels roles={base.granted_roles} />
                <Icon name="chevron" size={16} />
              </div>
            </a>
          ))}
        </div>
      )}
      <div className="knowledge-pagination pagination">
        <span>每页 20 个知识库</span>
        <div>
          <button
            className="secondary small"
            disabled={!offset || data.loading}
            onClick={() => setOffset(offset - 20)}
          >
            上一页
          </button>
          <span>第 {offset / 20 + 1} 页</span>
          <button
            className="secondary small"
            disabled={data.loading || (data.data?.length || 0) <= 20}
            onClick={() => setOffset(offset + 20)}
          >
            下一页
          </button>
        </div>
      </div>
      {create && (
        <BaseSettings
          busy={busy}
          setBusy={setBusy}
          onClose={() => setCreate(false)}
          onSaved={(base) => {
            setCreate(false);
            location.hash = "#/knowledge/" + base.id;
          }}
        />
      )}
    </>
  );
}

function BaseSettings({
  base,
  busy,
  setBusy,
  onClose,
  onSaved,
}: {
  base?: Base;
  onClose: () => void;
  onSaved: (base: Base) => void;
} & BusyProps) {
  const [name, setName] = useState(base?.name || ""),
    [roles, setRoles] = useState<GrantedRole[]>(base?.granted_roles || []),
    [key] = useState(crypto.randomUUID()),
    [error, setError] = useState<unknown>(null);
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!validLength(name, 1, 120)) return;
    setBusy(true);
    setError(null);
    try {
      const result = await api<Base>(
        base ? "/knowledge-bases/" + base.id : "/knowledge-bases",
        base ? "PATCH" : "POST",
        {
          name: name.trim(),
          granted_roles: roles.slice().sort(),
          ...(base
            ? { expected_version: base.version }
            : { submission_key: key }),
        },
      );
      onSaved(result);
    } catch (error) {
      setError(error);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal
      title={base ? "知识库设置" : "创建知识库"}
      busy={busy}
      onClose={onClose}
    >
      <form onSubmit={submit}>
        <div className="modal-body">
          <ErrorBox error={error} />
          <label>
            知识库名称
            <input
              required
              autoFocus
              disabled={busy}
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="例如：IT 服务指南"
            />
            <span className="field-hint">{length(name)} / 120 字</span>
          </label>
          <fieldset className="role-picker" disabled={busy}>
            <legend>允许访问的角色</legend>
            <div className="info">
              管理员始终可以管理本组织知识库。不勾选其他角色时，仅管理员可见。
            </div>
            {(["employee", "handler"] as GrantedRole[]).map((role) => (
              <label key={role}>
                <input
                  type="checkbox"
                  checked={roles.includes(role)}
                  onChange={(e) =>
                    setRoles(
                      e.target.checked
                        ? [...roles, role]
                        : roles.filter((value) => value !== role),
                    )
                  }
                />
                <span>{roleLabels[role]}</span>
              </label>
            ))}
          </fieldset>
        </div>
        <div className="modal-actions">
          <button
            className="secondary"
            type="button"
            disabled={busy}
            onClick={onClose}
          >
            取消
          </button>
          <button
            className="primary"
            disabled={busy || !validLength(name, 1, 120)}
          >
            {busy ? "正在保存…" : base ? "保存设置" : "创建"}
          </button>
        </div>
      </form>
    </Modal>
  );
}

export function KnowledgeDetail({
  id,
  context,
  busy,
  setBusy,
}: { id: string; context: Context } & BusyProps) {
  const admin = context.roles.includes("admin");
  const [q, setQ] = useState(""),
    [search, setSearch] = useState(""),
    [offset, setOffset] = useState(0),
    [removed, setRemoved] = useState(false);
  const data = useLoad(
    () =>
      Promise.all([
        api<Base>("/knowledge-bases/" + id),
        api<Doc[]>(
          `/documents?knowledge_base_id=${id}&q=${encodeURIComponent(q)}&offset=${offset}&limit=21${removed ? "&include_removed=true" : ""}`,
        ),
      ]),
    [id, q, offset, removed],
  );
  const [settings, setSettings] = useState(false),
    [upload, setUpload] = useState<Doc | "new" | null>(null),
    [history, setHistory] = useState<Doc | null>(null),
    [removing, setRemoving] = useState<Doc | null>(null),
    [error, setError] = useState<unknown>(null),
    [success, setSuccess] = useState("");
  const base = data.data?.[0];
  const docs = data.data?.[1];
  async function remove() {
    if (!removing) return;
    setBusy(true);
    setError(null);
    try {
      await api(`/documents/${removing.id}/remove`, "POST", {
        expected_version: removing.version,
      });
      setRemoving(null);
      setSuccess("文档已移除，不再允许新的读取或检索。");
      data.reload();
    } catch (error) {
      setError(error);
    } finally {
      setBusy(false);
    }
  }
  async function retry(doc: Doc) {
    if (!doc.latest_version) return;
    setBusy(true);
    setError(null);
    try {
      await api(
        `/documents/${doc.id}/versions/${doc.latest_version.id}/retry`,
        "POST",
      );
      setSuccess("已重新加入处理队列，请稍后刷新状态。");
      data.reload();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  if (!base)
    return (
      <>
        <a href="#/knowledge" className="back-link">
          <Icon name="arrow" size={16} />
          返回知识库
        </a>
        <section className="panel page-error">
          {data.loading ? (
            <Loading />
          ) : (
            <ErrorBox error={data.error} retry={data.reload} />
          )}
        </section>
      </>
    );
  return (
    <>
      <a href="#/knowledge" className="back-link">
        <Icon name="arrow" size={16} />
        返回知识库
      </a>
      <div className="page-heading knowledge-heading">
        <div>
          <span className="eyebrow">KNOWLEDGE / 文档管理</span>
          <h1>{base.name}</h1>
          <AccessLabels roles={base.granted_roles} />
        </div>
        <div className="heading-actions">
          <button
            className="secondary"
            disabled={busy || data.loading}
            onClick={data.reload}
          >
            <Icon name="refresh" />
            刷新
          </button>
          {admin && (
            <>
              <button
                className="secondary"
                disabled={busy}
                onClick={() => setSettings(true)}
              >
                设置授权
              </button>
              <button
                className="primary"
                disabled={busy}
                onClick={() => setUpload("new")}
              >
                <Icon name="plus" />
                上传文档
              </button>
            </>
          )}
        </div>
      </div>
      {admin && (
        <div className="info">
          上传后自动排队解析、分块和向量化。处理期间旧的可用版本继续提供检索；可点击刷新查看进度。扫描件暂不支持
          OCR。
        </div>
      )}
      <ErrorBox error={removing ? null : error} />
      {success && (
        <div className="success" role="status">
          {success}
        </div>
      )}
      <KnowledgeSearch key={id} baseId={id} />
      <section className="panel">
        <div className="panel-heading">
          <h2>文档资料</h2>
          {admin && (
            <label className="check-line compact">
              <input
                type="checkbox"
                checked={removed}
                onChange={(e) => {
                  setRemoved(e.target.checked);
                  setOffset(0);
                }}
              />
              包含已移除
            </label>
          )}
        </div>
        <div className="document-filter">
          <form
            className="search"
            onSubmit={(e) => {
              e.preventDefault();
              setQ(search.trim());
              setOffset(0);
            }}
          >
            <Icon name="search" size={17} />
            <input
              aria-label="搜索文档标题"
              placeholder="搜索文档标题…"
              value={search}
              maxLength={255}
              onChange={(e) => setSearch(e.target.value)}
            />
            <button type="submit" aria-label="执行文档搜索">
              <Icon name="chevron" size={16} />
            </button>
          </form>
          <span className="muted">PDF / DOCX / TXT / MD · 单文件 20 MB</span>
        </div>
        <ErrorBox error={data.error} retry={data.reload} />
        {data.loading ? (
          <Loading />
        ) : !docs?.length ? (
          <Empty
            title={q ? "没有匹配文档" : admin ? "暂无文档" : "暂无可用文档"}
          >
            <p className="muted">
              {admin
                ? "上传企业手册、流程或常见问题，开始积累资料。"
                : "待文档处理就绪并获得授权后，可在这里查看。"}
            </p>
          </Empty>
        ) : (
          <div className="table-scroll">
            <table className="document-table">
              <thead>
                <tr>
                  <th>文档 / 文件</th>
                  <th>版本</th>
                  <th>状态</th>
                  <th>大小</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {docs.slice(0, 20).map((doc) => (
                  <tr key={doc.id}>
                    <td>
                      <strong>{doc.title}</strong>
                      <div className="muted">
                        {doc.latest_version?.filename || "—"}
                      </div>
                      {doc.current_version &&
                        doc.latest_version?.id !== doc.current_version.id && (
                          <div className="field-hint">
                            仍使用就绪版本 v{doc.current_version.version_number}
                          </div>
                        )}
                    </td>
                    <td>v{doc.latest_version?.version_number || "—"}</td>
                    <td>
                      <DocStatus doc={doc} />
                      {doc.latest_version?.status === "ready" && (
                        <div className="field-hint">
                          {doc.latest_version.chunk_count} 个片段
                        </div>
                      )}
                      {doc.latest_version?.error_code && (
                        <div className="field-hint">
                          {processingErrors[doc.latest_version.error_code] ||
                            "处理失败，请联系管理员。"}
                        </div>
                      )}
                    </td>
                    <td className="nowrap muted">
                      {doc.latest_version
                        ? size(doc.latest_version.size_bytes)
                        : "—"}
                    </td>
                    <td>
                      <div className="document-actions">
                        <button
                          className="text-button"
                          disabled={
                            busy || doc.is_removed || !doc.latest_version
                          }
                          onClick={() => setHistory(doc)}
                        >
                          版本与原文
                        </button>
                        {admin && (
                          <>
                            {doc.latest_version?.status === "failed" && (
                              <button
                                className="text-button"
                                disabled={busy || doc.is_removed}
                                onClick={() => retry(doc)}
                              >
                                重试处理
                              </button>
                            )}
                            <button
                              className="text-button"
                              disabled={busy || doc.is_removed}
                              onClick={() => setUpload(doc)}
                            >
                              上传新版本
                            </button>
                            <button
                              className="text-button"
                              disabled={busy || doc.is_removed}
                              onClick={() => {
                                setError(null);
                                setRemoving(doc);
                              }}
                            >
                              移除
                            </button>
                          </>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <div className="pagination">
          <span>每页 20 份文档</span>
          <div>
            <button
              className="secondary small"
              disabled={!offset || data.loading}
              onClick={() => setOffset(offset - 20)}
            >
              上一页
            </button>
            <span>第 {offset / 20 + 1} 页</span>
            <button
              className="secondary small"
              disabled={data.loading || (docs?.length || 0) <= 20}
              onClick={() => setOffset(offset + 20)}
            >
              下一页
            </button>
          </div>
        </div>
      </section>
      {settings && (
        <BaseSettings
          base={base}
          busy={busy}
          setBusy={setBusy}
          onClose={() => setSettings(false)}
          onSaved={() => {
            setSettings(false);
            data.reload();
            setSuccess("知识库名称和授权已更新。");
          }}
        />
      )}
      {upload && (
        <UploadDocument
          baseId={id}
          memberId={context.membership_id}
          document={upload === "new" ? null : upload}
          busy={busy}
          setBusy={setBusy}
          onClose={() => setUpload(null)}
          onComplete={(result) => {
            setUpload(null);
            data.reload();
            setSuccess(
              result.document.is_removed
                ? "已找回上传结果，该文档随后已被移除。"
                : `文档已保存，版本状态为${statusLabels[result.uploaded_version.status]}。`,
            );
          }}
        />
      )}
      {history && (
        <DocumentVersions
          document={history}
          busy={busy}
          setBusy={setBusy}
          onClose={() => setHistory(null)}
        />
      )}
      {removing && (
        <Modal title="移除文档" busy={busy} onClose={() => setRemoving(null)}>
          <div className="modal-body">
            <ErrorBox error={error} />
            <p>
              确认移除“{removing.title}
              ”？移除后将禁止新的原文读取及检索，历史记录会保留。
            </p>
          </div>
          <div className="modal-actions">
            <button
              className="secondary"
              disabled={busy}
              onClick={() => setRemoving(null)}
            >
              取消
            </button>
            <button
              className="primary"
              disabled={busy}
              onClick={() => void remove()}
            >
              确认移除
            </button>
          </div>
        </Modal>
      )}
    </>
  );
}

interface PendingUpload {
  upload_key: string;
  filename: string;
  size: number;
  sha256: string;
  title: string;
  expected_version: number | null;
}
function UploadDocument({
  baseId,
  memberId,
  document,
  busy,
  setBusy,
  onClose,
  onComplete,
}: {
  baseId: string;
  memberId: string;
  document: Doc | null;
  onClose: () => void;
  onComplete: (result: UploadResult) => void;
} & BusyProps) {
  const storageKey = `knowops.document-upload.${memberId}.${baseId}.${document?.id || "new"}`;
  const [pending, setPending] = useState<PendingUpload | null>(() => {
    try {
      return JSON.parse(sessionStorage.getItem(storageKey) || "null");
    } catch {
      return null;
    }
  });
  const [file, setFile] = useState<File | null>(null),
    [title, setTitle] = useState(pending?.title || document?.title || ""),
    [expected, setExpected] = useState(
      pending?.expected_version ?? document?.version ?? null,
    ),
    [error, setError] = useState<unknown>(null),
    [stale, setStale] = useState(false);
  function finish(result: UploadResult) {
    sessionStorage.removeItem(storageKey);
    onComplete(result);
  }
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      if (
        !file.size ||
        file.size > 20 * 1024 * 1024 ||
        !/\.(pdf|docx|txt|md)$/i.test(file.name)
      )
        throw new Error("请选择不超过 20 MB 的 PDF、DOCX、TXT 或 MD 文件。");
      if (!document && !validLength(title, 1, 255))
        throw new Error("文档标题需为 1～255 字。");
      const hash = Array.from(
        new Uint8Array(
          await crypto.subtle.digest("SHA-256", await file.arrayBuffer()),
        ),
      )
        .map((value) => value.toString(16).padStart(2, "0"))
        .join("");
      if (
        pending &&
        (pending.sha256 !== hash || pending.filename !== file.name)
      )
        throw new Error(
          "为安全重试，请重新选择与原提交内容完全一致的文件，或先查询上传结果。",
        );
      const snapshot = pending || {
        upload_key: crypto.randomUUID(),
        filename: file.name,
        size: file.size,
        sha256: hash,
        title: title.trim(),
        expected_version: expected,
      };
      sessionStorage.setItem(storageKey, JSON.stringify(snapshot));
      setPending(snapshot);
      const params = new URLSearchParams({
        filename: snapshot.filename,
        upload_key: snapshot.upload_key,
        ...(document
          ? { expected_version: String(snapshot.expected_version) }
          : { title: snapshot.title }),
      });
      finish(
        await api<UploadResult>(
          document
            ? `/documents/${document.id}/versions?${params}`
            : `/knowledge-bases/${baseId}/documents?${params}`,
          "POST",
          file,
        ),
      );
    } catch (error) {
      setError(error);
      const status = errorOf(error).status;
      if (uploadWasDefinitelyRejected(status, errorOf(error).message)) {
        sessionStorage.removeItem(storageKey);
        setPending(null);
      }
      if (status === 409 && errorOf(error).message.includes("文档已更新"))
        setStale(true);
    } finally {
      setBusy(false);
    }
  }
  async function recover() {
    if (!pending) return;
    setBusy(true);
    setError(null);
    try {
      finish(
        await api<UploadResult>(
          `/knowledge-bases/${baseId}/uploads/${pending.upload_key}`,
        ),
      );
    } catch (error) {
      setError(
        errorOf(error).status === 404
          ? new Error("暂未查到上传结果，请选择原文件并按原标识重试。")
          : error,
      );
    } finally {
      setBusy(false);
    }
  }
  async function refreshVersion() {
    if (!document) return;
    setBusy(true);
    try {
      const latest = await api<Doc>("/documents/" + document.id);
      setExpected(latest.version);
      setStale(false);
      setError(null);
    } catch (error) {
      setError(error);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal
      title={document ? "上传新版本" : "上传文档"}
      busy={busy}
      onClose={onClose}
    >
      <form onSubmit={submit}>
        <div className="modal-body">
          <ErrorBox error={error} />
          {pending && (
            <div className="info">
              已保留“{pending.filename}
              ”的上传标识。可以查询结果，或重新选择原文件安全重试。
              <button
                type="button"
                className="text-button"
                disabled={busy}
                onClick={() => void recover()}
              >
                查询上传结果
              </button>
            </div>
          )}
          {stale && (
            <button
              type="button"
              className="secondary full"
              disabled={busy}
              onClick={() => void refreshVersion()}
            >
              读取最新文档版本后重试
            </button>
          )}
          <label>
            选择文件
            <input
              type="file"
              accept=".pdf,.docx,.txt,.md"
              disabled={busy || (!!pending && !!file)}
              onChange={(e) => {
                const selected = e.target.files?.[0] || null;
                setFile(selected);
                if (selected && !document && !pending)
                  setTitle(selected.name.replace(/\.[^.]+$/, ""));
              }}
            />
            <span className="field-hint">
              支持 PDF、DOCX、UTF-8 TXT/MD，单文件最多 20 MB
            </span>
          </label>
          <label>
            文档标题
            <input
              value={title}
              required
              disabled={busy || !!pending || !!document}
              onChange={(e) => setTitle(e.target.value)}
            />
            <span className="field-hint">{length(title)} / 255 字</span>
          </label>
          <div className="info">
            上传后保存为待解析版本。新版本尚未就绪时，旧的可用版本继续保留。
          </div>
        </div>
        <div className="modal-actions">
          <button
            className="secondary"
            type="button"
            disabled={busy}
            onClick={onClose}
          >
            取消
          </button>
          <button className="primary" disabled={busy || !file || stale}>
            {busy ? "正在校验并保存…" : pending ? "按原文件重试" : "确认上传"}
          </button>
        </div>
      </form>
    </Modal>
  );
}

function DocumentVersions({
  document,
  busy,
  setBusy,
  onClose,
}: { document: Doc; onClose: () => void } & BusyProps) {
  const [offset, setOffset] = useState(0),
    [error, setError] = useState<unknown>(null);
  const data = useLoad(
    () =>
      api<Version[]>(
        `/documents/${document.id}/versions?offset=${offset}&limit=20`,
      ),
    [document.id, offset],
  );
  async function download(version: Version) {
    setBusy(true);
    setError(null);
    try {
      const blob = await api<Blob>(
        `/documents/${document.id}/versions/${version.id}/content`,
        "GET",
        undefined,
        "blob",
      );
      const url = URL.createObjectURL(blob),
        link = window.document.createElement("a");
      link.href = url;
      link.download = version.filename;
      window.document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) {
      setError(error);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal title="文档版本与原文" busy={busy} onClose={onClose}>
      <div className="modal-body">
        <h3>{document.title}</h3>
        <ErrorBox error={error || data.error} retry={data.reload} />
        {data.loading ? (
          <Loading />
        ) : (
          data.data?.map((version) => (
            <article className="version-row" key={version.id}>
              <div>
                <strong>
                  v{version.version_number} · {statusLabels[version.status]}
                  {document.current_version_id === version.id
                    ? " · 当前可用"
                    : ""}
                </strong>
                <p>
                  {version.filename} · {size(version.size_bytes)}
                </p>
                <small>{date(version.created_at)}</small>
                {version.error_code && (
                  <p>
                    {processingErrors[version.error_code] ||
                      "处理失败，请联系管理员。"}
                  </p>
                )}
              </div>
              <button
                className="secondary small"
                disabled={busy}
                onClick={() => void download(version)}
              >
                下载原文
              </button>
            </article>
          ))
        )}
        <div className="pagination">
          <button
            className="secondary small"
            disabled={!offset || busy || data.loading}
            onClick={() => setOffset(offset - 20)}
          >
            上一页
          </button>
          <span>第 {offset / 20 + 1} 页</span>
          <button
            className="secondary small"
            disabled={busy || data.loading || (data.data?.length || 0) < 20}
            onClick={() => setOffset(offset + 20)}
          >
            下一页
          </button>
        </div>
      </div>
    </Modal>
  );
}
