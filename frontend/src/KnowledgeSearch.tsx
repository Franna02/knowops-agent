import { useRef, useState, useEffect, type FormEvent } from "react";
import { api } from "./api";
import { ErrorBox, Empty } from "./ui";

interface Hit {
  chunk_id: string;
  document_id: string;
  document_title: string;
  filename: string;
  version_id: string;
  version_number: number;
  content: string;
  page_number: number | null;
  section_title: string | null;
  score: number;
}
interface Answer {
  status: "answered" | "insufficient" | "unavailable";
  message: string;
  claims: { text: string; evidence: { source_id: number; quote: string }[] }[];
  hits: Hit[];
}

export function KnowledgeSearch({ baseId }: { baseId: string }) {
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<Hit[] | null>(null);
  const [working, setWorking] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [mode, setMode] = useState<"answer" | "search">("answer");
  const sequence = useRef(0);
  useEffect(
    () => () => {
      sequence.current++;
    },
    [],
  );
  async function search(event: FormEvent) {
    event.preventDefault();
    const current = ++sequence.current;
    setWorking(true);
    setError(null);
    setHits(null);
    setAnswer(null);
    try {
      const result = await api<Answer>(
        "/knowledge/" + mode,
        "POST",
        {
          query: query.trim(),
          knowledge_base_id: baseId,
          top_k: 5,
          min_score: 0.35,
        },
        "json",
        mode === "answer" ? 110000 : 15000,
      );
      if (current === sequence.current) {
        setHits(result.hits);
        if (mode === "answer") setAnswer(result);
      }
    } catch (e) {
      if (current === sequence.current) setError(e);
    } finally {
      if (current === sequence.current) setWorking(false);
    }
  }
  async function download(hit: Hit) {
    setError(null);
    try {
      const blob = await api<Blob>(
        `/documents/${hit.document_id}/versions/${hit.version_id}/content`,
        "GET",
        undefined,
        "blob",
      );
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = hit.filename;
      anchor.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) {
      setError(e);
    }
  }
  return (
    <section className="panel knowledge-retrieval">
      <h2>知识问答</h2>
      <p className="muted">
        根据当前知识库的可用资料回答，每条结论可查看引用原文。 AI
        问答会将问题与相关片段发送至已配置的模型服务；勾选“仅检索原文”可只在本机检索。
      </p>
      <form onSubmit={search} className="retrieval-form">
        <input
          aria-label="知识检索问题"
          value={query}
          maxLength={300}
          placeholder="例如：忘记 VPN 密码应该怎么处理？"
          onChange={(e) => setQuery(e.target.value)}
          disabled={working}
        />
        <button className="primary" disabled={working || !query.trim()}>
          {working
            ? mode === "answer"
              ? "正在生成…"
              : "正在检索…"
            : mode === "answer"
              ? "生成答案"
              : "检索"}
        </button>
      </form>
      <label className="check-line">
        <input
          type="checkbox"
          disabled={working}
          checked={mode === "search"}
          onChange={(e) => setMode(e.target.checked ? "search" : "answer")}
        />
        仅检索原文
      </label>
      <ErrorBox error={error} />
      {answer && (
        <div className="knowledge-answer" role="status">
          <p className={answer.status === "answered" ? "muted" : "info"}>
            {answer.message}
          </p>
          {answer.claims.map((claim, index) => (
            <div key={index} className="answer-claim">
              <p>
                {claim.text}{" "}
                {Array.from(
                  new Set(claim.evidence.map((e) => e.source_id)),
                ).map((id) => (
                  <a
                    key={id}
                    href={`#source-${baseId}-${id}`}
                    onClick={(event) => {
                      event.preventDefault();
                      document
                        .getElementById(`source-${baseId}-${id}`)
                        ?.scrollIntoView({ behavior: "smooth" });
                    }}
                    aria-label={`查看引用 ${id}`}
                  >
                    [{id}]{" "}
                  </a>
                ))}
              </p>
              <details>
                <summary>查看本条依据</summary>
                {claim.evidence.map((e, i) => (
                  <blockquote key={i}>
                    [{e.source_id}] {e.quote}
                  </blockquote>
                ))}
              </details>
            </div>
          ))}
        </div>
      )}
      {hits && !hits.length && (
        <Empty title="暂无相关资料">
          <p>
            没有找到达到相似度门槛的可用片段。可调整问题，或提交工单寻求帮助。
          </p>
        </Empty>
      )}
      {hits?.map((hit, index) => (
        <article
          className="retrieval-hit"
          key={hit.chunk_id}
          id={`source-${baseId}-${index + 1}`}
        >
          <div>
            <strong>
              {index + 1}. {hit.document_title}
            </strong>
            <span className="muted">
              {" "}
              · v{hit.version_number}
              {hit.page_number ? ` · 第 ${hit.page_number} 页` : ""}
              {hit.section_title ? ` · ${hit.section_title}` : ""}
            </span>
          </div>
          <p className="retrieval-excerpt">{hit.content}</p>
          <div className="retrieval-source">
            <span className="muted">余弦相似度 {hit.score.toFixed(3)}</span>
            <button className="text-button" onClick={() => download(hit)}>
              下载来源版本
            </button>
          </div>
        </article>
      ))}
      {hits && (
        <p className="field-hint">
          相似度仅用于排序，不代表答案正确率。AI
          回答仍需核对原文，资料不足时可提交工单。
        </p>
      )}
    </section>
  );
}
